"""Same-origin web transport for the local desktop engine and score service.

Run with the desktop application's virtualenv. Beyond that environment (which
already ships numpy, soundfile and torch) this module adds no dependencies.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import mimetypes
import os
from pathlib import Path
import queue
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, unquote, urlsplit
import uuid
import zipfile

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import score_bridge

ACTIVE = {"queued", "loading", "separating", "cancelling", "preparing"}
MAX_UPLOAD = 512 * 1024 * 1024
INPUT_FORMATS = (".mp4", ".mov", ".webm", ".mkv", ".m4v", ".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg")
CACHE_LIMIT_BYTES = int(os.environ.get("SOUND_SKETCH_CACHE_LIMIT_MB", "4096")) * 1024 * 1024
DATA_RETENTION_SECONDS = int(os.environ.get("SOUND_SKETCH_RETENTION_DAYS", "30")) * 24 * 60 * 60


class APIError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def atomic_json(path, value):
    """Write JSON atomically, using a unique temp name so concurrent writers cannot interleave."""
    path = Path(path)
    temp = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        temp.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
        # Windows can briefly refuse os.replace when a scanner or reader holds the
        # target handle; a short backoff avoids surfacing that as a failed request.
        for attempt in range(5):
            try:
                temp.replace(path)
                break
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.05 * (attempt + 1))
    finally:
        temp.unlink(missing_ok=True)


def _tree_size(path):
    return sum(item.stat().st_size for item in path.rglob("*") if item.is_file()) if path.exists() else 0


def _strip_peaks(job):
    """Return a shallow copy of a job whose stem entries carry no waveform peaks.

    Peaks are ~180 floats per stem; keeping them in list responses or in
    state.json would make every poll and every state write megabytes large.
    """
    job = dict(job)
    stems = job.get("stems")
    if stems:
        job["stems"] = [{key: value for key, value in stem.items() if key != "peaks"} for stem in stems]
    return job


def validate_mix(mix, job):
    names = {track["name"] for track in job["stems"]}
    if not isinstance(mix, dict) or not isinstance(mix.get("weights", {}), dict):
        raise APIError("混音数据格式无效")
    for name, volume in mix.get("weights", {}).items():
        if name not in names or type(volume) not in (float, int) or not 0 <= volume <= 1:
            raise APIError("请检查轨道音量")
    for key in ("muted", "solo"):
        values = mix.get(key, [])
        if not isinstance(values, list) or any(item not in names for item in values):
            raise APIError("请检查静音和独奏轨道")
    loop = mix.get("loop")
    if loop is not None:
        if not isinstance(loop, dict) or not all(type(loop.get(k)) in (float, int) for k in ("start", "end")):
            raise APIError("循环区间无效")
        if not 0 <= loop["start"] < loop["end"] <= job.get("duration", 0) + .01:
            raise APIError("循环区间越界")


class Service:
    def __init__(self, data_dir, engine_root):
        sys.path.insert(0, str(engine_root))
        from app.separation_engine import SeparationEngine, SeparationCancelled, _find_ffmpeg, _file_fingerprint
        from app.export_worker import ExportWorker
        from app.constants import LABELS, MODELS
        import soundfile as sf
        import torch
        self.sf, self.torch = sf, torch
        self.Engine, self.Cancelled, self.Exporter = SeparationEngine, SeparationCancelled, ExportWorker
        self.labels, self.models = LABELS, MODELS
        self.ffmpeg = _find_ffmpeg
        self.file_fingerprint = _file_fingerprint
        self.data = Path(data_dir).resolve()
        self.data.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.tasks = queue.Queue()
        self.events = {}
        self.jobs = {}
        self.exports = {}
        self.conversions = {}
        self.settings = {"device": "auto", "model_cache_dir": "", "model": "htdemucs_6s"}
        self.state_file = self.data / "state.json"
        self.persist_lock = threading.Lock()
        self.peaks_cache = {}
        self.token = None
        self._load_state()
        self.engine = self.Engine()
        from app.separation_engine import DEFAULT_HUB, missing_weights, model_health, file_status
        self.default_cache = str(DEFAULT_HUB)
        self.missing_weights = missing_weights
        self.model_health, self.file_status = model_health, file_status
        self.lifecycle = threading.RLock()
        if not os.getenv("MW_MANAGED"):
            self.cleanup_stale_data()
        for archive in (self.data / "exports").glob("*/stems.zip"):
            key = archive.parent.name
            if re.fullmatch("[0-9a-f]{32}", key) and zipfile.is_zipfile(archive):
                self.exports[key] = {"id": key, "status": "completed", "message": "导出完成",
                                     "url": f"/api/exports/{key}/download", "created": archive.stat().st_mtime}
        self.thread = threading.Thread(target=self._run_queue, daemon=True, name="separation-queue")
        self.thread.start()

    def _load_state(self):
        """Restore settings and job history, tolerating a truncated or zeroed state file."""
        if not self.state_file.exists():
            return
        try:
            state = json.loads(self.state_file.read_text(encoding="utf-8"))
        except (ValueError, OSError) as error:
            backup = self.state_file.with_name("state.json.corrupt")
            try:
                self.state_file.replace(backup)
                logging.warning("state.json unreadable (%s); moved to %s", error, backup.name)
            except OSError:
                logging.warning("state.json unreadable (%s); starting with empty history", error)
            return
        if not isinstance(state, dict):
            logging.warning("state.json has unexpected shape; starting with empty history")
            return
        self.settings.update(state.get("settings", {}))
        for job in state.get("jobs", []):
            if not isinstance(job, dict) or "id" not in job:
                continue
            if job.get("status") in ACTIVE:
                job.update(status="interrupted", message="服务重启，点击重试继续")
            for record in job.get("scores", {}).values():
                if record.get("phase") == "sending" or (record.get("phase") == "waiting" and job.get("status") == "completed"):
                    record.update(phase="failed", error="提交时服务中断，请先查看谱库，或使用已有音轨重试。")
            self.jobs[job["id"]] = job

    def persist(self):
        # Snapshot inside the persist lock so a slow writer can never be
        # overtaken by a newer snapshot (lock order: persist_lock -> lock).
        with self.persist_lock:
            with self.lock:
                state = {"settings": dict(self.settings), "jobs": [_strip_peaks(job) for job in self.jobs.values()]}
            atomic_json(self.state_file, state)

    def capabilities(self):
        cache = self.settings["model_cache_dir"] or self.default_cache
        models = ROOT.parent / "Fretveil" / "models"
        health = self.model_health(cache)
        if score_bridge.PORT:
            health["score"] = {
                "nmp.onnx": self.file_status(models / "nmp.onnx",
                    "2c3c1d144bfa61ad236e92e169c13535c880469a12a047d4e73451f2c059a0ec"),
                "GeneralUser-GS.sf2": self.file_status(models / "GeneralUser-GS.sf2",
                    "9575028c7a1f589f5770fccc8cff2734566af40cd26ed836944e9a5152688cfe"),
            }
        return {"originalScore": True, "scoreVersions": True, "soloLead": True, "scoreClip": True, "modelHealth": health, "scorePort": score_bridge.PORT, "autoScore": bool(score_bridge.SECRET and score_bridge.PORT),
                "tunings": score_bridge.TUNINGS, "missingWeights": {
                    m["id"]: self.missing_weights(m["id"], self.settings["model_cache_dir"])
                    for m in self.models}, "name": "Sound Sketch", "models": self.models, "device": self.engine.device_label,
                "cuda": self.torch.cuda.is_available(), "ffmpeg": bool(self.ffmpeg()),
                "formats": ["flac", "wav"] + (["mp3"] if self.ffmpeg() else []),
                "inputFormats": [suffix.lstrip(".") for suffix in INPUT_FORMATS],
                "maxUploadBytes": MAX_UPLOAD, "settings": self.settings}

    def job(self, identifier, include_peaks=False):
        with self.lock:
            if identifier not in self.jobs:
                raise APIError("任务不存在", 404)
            job = dict(self.jobs[identifier])
        return job if include_peaks else _strip_peaks(job)

    def update(self, identifier, **changes):
        """Apply changes to a known job; unknown ids are logged instead of raising.

        Background workers call this after cancellation or cleanup may already
        have removed the job; raising there would kill the queue thread.
        """
        with self.lock:
            job = self.jobs.get(identifier)
            if job is None:
                logging.warning("Ignoring update for unknown job: %s", identifier)
                return False
            previous_status = job.get("status")
            if (previous_status in ("cancelled", "cancelling") and changes.get("status") and
                    changes["status"] not in ("queued", "cancelled", "failed")):
                raise self.Cancelled()
            job.update(changes)
            should_persist = previous_status != job.get("status") or any(
                key in changes for key in {"stems", "mix", "fingerprint", "decoded_source", "ncm_metadata", "scores"}
            )
        if should_persist:
            self.persist()
        return True

    @staticmethod
    def _save_upload(stream, size, target_path):
        digest = hashlib.sha256()
        try:
            with target_path.open("wb") as destination:
                remaining = size
                while remaining:
                    chunk = stream.read(min(1024 * 1024, remaining))
                    if not chunk:
                        raise APIError("文件上传中断")
                    destination.write(chunk)
                    digest.update(chunk)
                    remaining -= len(chunk)
        except Exception:
            target_path.unlink(missing_ok=True)
            raise
        return digest.hexdigest()

    def submit(self, filename, model, stream, size, score=None):
        if score is not None:
            if not score_bridge.PORT or not score_bridge.SECRET or model not in {"direct", "htdemucs_6s"}:
                raise APIError("请从工作台启动并选择五轨模型或已有吉他轨")
            score = score_bridge.prepare(score, automatic=True)
        if model != "direct" and model not in {m["id"] for m in self.models}:
            raise APIError("未知模型")
        filename = Path(filename.replace("\\", "/")).name
        suffix = Path(filename).suffix.lower()
        if suffix not in INPUT_FORMATS:
            raise APIError("请选择 MP3、WAV、FLAC、M4A、AAC、OGG 音频或 MP4 视频")
        if not 0 < size <= MAX_UPLOAD:
            raise APIError("音频文件大小需在 0–512 MB 之间", 413)
        identifier = uuid.uuid4().hex
        folder = self.data / "jobs" / identifier
        folder.mkdir(parents=True, exist_ok=True)
        source = folder / ("source" + suffix)
        digest = self._save_upload(stream, size, source)
        job = {"id": identifier, "name": filename, "model": model, "status": "queued",
               "message": "已加入队列", "created": time.time(), "size": size,
               "suffix": suffix, "fingerprint": digest, "stems": [], "mix": None,
               "ncm": suffix == ".ncm"}
        if score is not None:
            job["scores"] = {"guitar": dict(score, phase="waiting", stamp=job["created"])}
        with self.lock:
            self.jobs[identifier] = job
            self.events[identifier] = threading.Event()
        self.persist()
        self.tasks.put(identifier)
        return dict(job)

    def convert_ncm(self,*args):
        raise APIError("请选择普通音频或视频文件。",400)


    def cancel(self, identifier):
        with self.lock:
            job = self.jobs.get(identifier)
            if job is None:
                raise APIError("任务不存在", 404)
            if job["status"] not in ACTIVE:
                return _strip_peaks(job)
            self.events[identifier].set()
            queued = job["status"] == "queued"
            job.update(status="cancelled" if queued else "cancelling",
                       message="已取消" if queued else "等待引擎安全结束当前计算…")
        self.persist()
        return self.job(identifier)

    def retry(self, identifier):
        with self.lock:
            job = self.jobs.get(identifier)
            if not job or job["status"] not in {"failed", "cancelled", "interrupted"}:
                raise APIError("只能重试失败、取消或中断的任务", 409)
            self.events[identifier] = threading.Event()
            job.update(status="queued", message="已重新加入队列")
        self.persist()
        self.tasks.put(identifier)
        return self.job(identifier)

    def source(self, job):
        return self.data / "jobs" / job["id"] / ("source" + job["suffix"])

    def playable_source(self, job):
        """Return browser/decode input. NCM's raw container is never sent to audio APIs."""
        decoded = job.get("decoded_source")
        if decoded:
            return self.data / "jobs" / job["id"] / decoded
        return self.source(job)

    def _prepare_input(self, job):
        return self.source(job)

    def cache(self, job):
        return self.data / "cache" / (job["fingerprint"] + "_" + job["model"])

    def _peaks_file(self, identifier):
        return self.data / "jobs" / identifier / "peaks.json"

    def peaks(self, identifier):
        """Return the waveform preview map for one job, from memory, disk or the stems."""
        with self.lock:
            cached = self.peaks_cache.get(identifier)
        if cached:
            return cached
        path = self._peaks_file(identifier)
        if path.exists():
            try:
                stored = json.loads(path.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                stored = None
            if isinstance(stored, dict) and stored:
                with self.lock:
                    self.peaks_cache[identifier] = stored
                return stored
        return {}

    def _write_peaks(self, identifier, mapping):
        if not mapping:
            return
        with self.lock:
            self.peaks_cache[identifier] = mapping
        path = self._peaks_file(identifier)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            atomic_json(path, mapping)
        except OSError:
            logging.warning("Could not persist waveform peaks for %s", identifier)

    def cleanup_stale_data(self):
        cutoff = time.time() - DATA_RETENTION_SECONDS
        with self.lock:
            stale = [identifier for identifier, job in self.jobs.items()
                     if job.get("created", 0) < cutoff and job.get("status") not in ACTIVE]
            for identifier in stale:
                self.jobs.pop(identifier, None)
                self.events.pop(identifier, None)
                # The job record is gone, so its in-memory peaks cannot be served.
                self.peaks_cache.pop(identifier, None)
        for identifier in stale:
            shutil.rmtree(self.data / "jobs" / identifier, ignore_errors=True)
        for name in ("exports", "conversions"):
            root = self.data / name
            if root.exists():
                for folder in root.iterdir():
                    if folder.is_dir() and folder.stat().st_mtime < cutoff:
                        shutil.rmtree(folder, ignore_errors=True)
        changed = self._enforce_cache_limit()
        if stale or changed:
            self.persist()

    def _reconcile_peaks_cache(self):
        """Drop memo entries whose job no longer exists, so memory stays bounded."""
        with self.lock:
            for identifier in list(self.peaks_cache):
                if identifier not in self.jobs:
                    self.peaks_cache.pop(identifier, None)

    def _enforce_cache_limit(self, protected=()):
        # Run before the early return below: the memo must be reconciled even when
        # no cache directory exists yet (fresh install, or right after clear_data).
        self._reconcile_peaks_cache()
        root = self.data / "cache"
        if not root.exists() or CACHE_LIMIT_BYTES <= 0:
            return False
        protected = {Path(path).resolve() for path in protected}
        folders = [folder for folder in root.iterdir() if folder.is_dir()]
        sizes = {folder: _tree_size(folder) for folder in folders}
        total = sum(sizes.values())
        changed = False
        for folder in sorted(folders, key=lambda item: item.stat().st_mtime):
            if total <= CACHE_LIMIT_BYTES:
                break
            with self.lock:
                exporting = any(e.get("status") == "exporting" and e.get("cache") == folder.name
                                for e in self.exports.values())
            if exporting or folder.resolve() in protected:
                continue
            shutil.rmtree(folder, ignore_errors=True)
            if folder.exists():
                continue
            total -= sizes[folder]
            evicted = []
            with self.lock:
                for identifier, job in self.jobs.items():
                    if job.get("status") == "completed" and self.cache(job) == folder:
                        job.update(status="interrupted", message="缓存已按容量上限清理，请重新分轨", stems=[])
                        evicted.append(identifier)
                        changed = True
            for identifier in evicted:
                # The stems are gone, so stale peaks must not be served either.
                with self.lock:
                    self.peaks_cache.pop(identifier, None)
                self._peaks_file(identifier).unlink(missing_ok=True)
        return changed

    def clear_data(self):
        with self.lock:
            if any(job.get("status") in ACTIVE for job in self.jobs.values()):
                raise APIError("请等待任务结束后再清理数据", 409)
            if any(export.get("status") == "exporting" for export in self.exports.values()):
                raise APIError("请等待导出结束后再清理数据", 409)
            if any(conversion.get("status") == "converting" for conversion in self.conversions.values()):
                raise APIError("请等待 NCM 转换结束后再清理数据", 409)
        before = _tree_size(self.data)
        for name in ("jobs", "cache", "exports", "conversions"):
            shutil.rmtree(self.data / name, ignore_errors=True)
            (self.data / name).mkdir(parents=True, exist_ok=True)
        with self.lock:
            self.jobs.clear()
            self.events.clear()
            self.exports.clear()
            self.conversions.clear()
            self.peaks_cache.clear()
        self.persist()
        return {"cleared": True, "freedBytes": max(0, before - _tree_size(self.data))}

    def _run_queue(self):
        while True:
            identifier = self.tasks.get()
            try:
                self._separate(identifier)
            except self.Cancelled:
                self._safe_update(identifier, status="cancelled", message="任务已安全取消")
            except Exception as exc:
                logging.exception("Separation failed: %s", identifier)
                self._safe_update(identifier, status="failed", message=str(exc))
            finally:
                self.tasks.task_done()

    def _safe_update(self, identifier, **changes):
        """Never let bookkeeping errors escape the queue loop and kill the thread."""
        try:
            self.update(identifier, **changes)
        except Exception:
            logging.exception("Could not record job state for %s", identifier)

    def _separate(self, identifier):
        with self.lock:
            job = self.jobs.get(identifier)
            if job is None:
                logging.warning("Skipping separation for unknown job: %s", identifier)
                return
            job = dict(job)
            event = self.events[identifier]
            if job["status"] != "queued" or event.is_set():
                return
            settings = dict(self.settings)
            self.jobs[identifier].update(status="preparing", message="正在检查音频与缓存…")
        self.persist()
        input_source = self._prepare_input(job)
        if job["suffix"] == ".ncm":
            # The engine fingerprints the decoded audio, so NCM cache folders
            # must use that same fingerprint rather than the encrypted upload.
            decoded_fingerprint = self.file_fingerprint(str(input_source))
            if job.get("fingerprint") != decoded_fingerprint:
                self.update(identifier, fingerprint=decoded_fingerprint,
                            decoded_fingerprint=decoded_fingerprint)
                job = self.job(identifier)
        output = self.cache(job)
        output.parent.mkdir(parents=True, exist_ok=True)
        self.engine.configure(model_name=job["model"], device_preference=settings["device"],
                              model_cache_dir=settings["model_cache_dir"] or self.default_cache)
        manifest = self.engine.find_cache(str(input_source), str(output))
        cached = False
        if manifest:
            try:
                names = manifest["stems"]
                pan = bool(manifest.get("pan_guitar"))
                result = {}, names, manifest["samplerate"], manifest.get("elapsed", 0.), pan
                os.utime(output, None)
                cached = True
            except Exception:
                logging.warning("Unreadable cache, rebuilding: %s", output)
        if event.is_set():
            raise self.Cancelled()
        if not cached and job["model"] == "direct":
            self.update(identifier, status="preparing", message="正在载入已有吉他轨…")
            result = self.engine.import_guitar(input_source, output, event.is_set)
        elif not cached:
            # A previous incomplete cache must never appear committed.
            (output / "manifest.json").unlink(missing_ok=True)
            self.update(identifier, status="loading", message="正在加载本地分轨模型…")
            if not self.engine.is_loaded():
                self.engine.load_model()
            if event.is_set():
                raise self.Cancelled()
            self.update(identifier, status="separating", message=f"正在使用 {self.engine.device_label} 分离音轨…")
            result = self.engine.separate(str(input_source), str(output), is_cancelled=event.is_set,
                                          progress=lambda message: self.update(identifier, message=message))
        if event.is_set():
            raise self.Cancelled()
        stems, names, sr, elapsed, guitar = result
        available = list(names)
        if guitar:
            available.extend(["guitar_left", "guitar_right"])
        stored_peaks = self.peaks(identifier)
        wave_peaks = {}
        descriptions = []
        for name in available:
            info = self.sf.info(str(output / (name + ".flac")))
            # Prefer the sidecar (cache hit stays instant), then the in-memory
            # tensor, and only re-decode the file as a last resort. Waveform
            # previews are decorative: a failure must never fail the job.
            # `name in stored_peaks` rather than truthiness: an empty list means
            # "already known to have no readable waveform", so do not retry it.
            values = stored_peaks[name] if name in stored_peaks else None
            if values is None:
                try:
                    wav = stems.get(name)
                    if wav is None and isinstance(guitar, dict):
                        wav = guitar.get("left" if name == "guitar_left" else "right")
                    values = (self._tensor_peaks(wav) if wav is not None
                              else self._audio_peaks(output / (name + ".flac")))
                except Exception as error:
                    logging.warning("Waveform preview unavailable for %s/%s: %s", identifier, name, error)
                    values = []
            wave_peaks[name] = values
            descriptions.append({"name": name, "label": self.labels.get(name, name),
                                 "url": f"/api/jobs/{identifier}/audio/{name}",
                                 "duration": info.duration, "sampleRate": info.samplerate,
                                 "experimental": name.startswith("guitar_")})
        if not descriptions:
            raise RuntimeError("缓存分轨文件缺失，请重试任务")
        self._write_peaks(identifier, wave_peaks)
        message = "吉他轨已就绪" if job["model"] == "direct" else "分离完成"
        self.update(identifier, status="completed", message="缓存已恢复" if cached else message,
                    cached=cached, elapsed=elapsed, sampleRate=sr, stems=descriptions,
                    original=f"/api/jobs/{identifier}/original", duration=max(s["duration"] for s in descriptions))
        with self.lifecycle:
            # Snapshot before eviction and before running the next separation.
            request = job.get("scores", {}).get("guitar")
            if request and request["phase"] == "waiting" and identifier in self.jobs:
                try:
                    score_bridge.start(self, self.job(identifier), request, automatic=True)
                except Exception:
                    # A failed transcription must never discard a successful separation.
                    logging.exception("Auto transcription failed for %s", identifier)
            if self._enforce_cache_limit(protected=(output,)):
                self.persist()

    def _audio_peaks(self, path, count=180):
        """Waveform preview read from disk. Decorative only: never raises.

        A stem that cannot be decoded is still reported by the caller's sf.info()
        check, so failing here would only turn a cosmetic feature into a job error.
        """
        peaks = []
        try:
            with self.sf.SoundFile(str(path)) as audio:
                total = len(audio)
                for index in range(count):
                    frames = (index + 1) * total // count - index * total // count
                    block = audio.read(frames, dtype="float32", always_2d=True)
                    peaks.append(float(abs(block).max()) if block.size else 0.0)
        except Exception as error:
            logging.warning("Could not read waveform preview from %s: %s", path, error)
            return []
        maximum = max(peaks, default=0.0)
        # 三位小数足够画波形，体积比全精度小数约省 60%。
        return [round(value / maximum, 3) for value in peaks] if maximum > 1e-7 else peaks

    @staticmethod
    def _tensor_peaks(wav, count=180):
        """Waveform preview straight from the in-memory stem, no re-decode."""
        mono = wav.detach().abs()
        if mono.dim() > 1:
            mono = mono.amax(dim=0)
        total = mono.numel()
        if not total:
            return []
        peaks = []
        for index in range(count):
            start = index * total // count
            end = (index + 1) * total // count
            peaks.append(float(mono[start:end].max()) if end > start else 0.0)
        maximum = max(peaks)
        return [round(value / maximum, 3) for value in peaks] if maximum > 1e-7 else peaks

    def set_settings(self, data):
        with self.lock:
            if any(j["status"] in ACTIVE for j in self.jobs.values()):
                raise APIError("请等待队列结束后更改计算设置", 409)
        device = data.get("device", "auto")
        model = data.get("model", "htdemucs_6s")
        if device not in {"auto", "cpu", "cuda"} or model not in {m["id"] for m in self.models}:
            raise APIError("设备或模型无效")
        if device == "cuda" and not self.torch.cuda.is_available():
            raise APIError("当前 Python 环境没有可用 CUDA 设备")
        cache = str(data.get("model_cache_dir", "")).strip()
        if cache:
            path = Path(cache)
            if not path.is_absolute():
                raise APIError("模型缓存目录必须是绝对路径")
            path.mkdir(parents=True, exist_ok=True)
        with self.lock:
            self.settings = {"device": device, "model": model, "model_cache_dir": cache}
            settings = dict(self.settings)
        self.persist()
        return settings

    def start_export(self, identifier, data):
        job = self.job(identifier)
        if job["status"] != "completed":
            raise APIError("请先完成音轨分离", 409)
        names = data.get("stems", [])
        available = {s["name"] for s in job["stems"]}
        if not isinstance(names, list) or any(n not in available for n in names):
            raise APIError("导出轨道无效")
        fmt = str(data.get("format", "flac")).lower()
        if fmt not in self.capabilities()["formats"]:
            raise APIError("导出格式不可用")
        if len(names) != len(set(names)):
            raise APIError("导出轨道重复")
        if not names and not data.get("mixdown"):
            raise APIError("请选择轨道或当前混音")
        validate_mix(data.get("mix", {}), job)
        payload = {**data, "stems": names, "format": fmt}
        export_id = uuid.uuid4().hex
        with self.lock:
            if any(e["status"] == "exporting" for e in self.exports.values()):
                raise APIError("请等待当前导出完成", 409)
            self.exports[export_id] = {"id": export_id, "cache": self.cache(job).name, "status": "exporting", "message": "正在导出…",
                                       "created": time.time()}
        threading.Thread(target=self._export, args=(export_id, job, payload), daemon=True).start()
        return dict(self.exports[export_id])

    def _record_export(self, export_id, **changes):
        """Update an export record only while it still exists (clear_data may drop it)."""
        with self.lock:
            record = self.exports.get(export_id)
            if record is None:
                return False
            record.update(changes)
            return True

    def _export(self, export_id, job, data):
        try:
            destination = self.data / "exports" / export_id
            destination.mkdir(parents=True, exist_ok=True)
            available = [s["name"] for s in job["stems"]]
            mix = data.get("mix", {})
            weights = {n: max(0., min(1., float(mix.get("weights", {}).get(n, 0 if n.startswith("guitar_") else 1)))) for n in available}
            mix_state = {"weights": weights, "muted": [n for n in mix.get("muted", []) if n in available],
                         "solo": [n for n in mix.get("solo", []) if n in available]}
            worker = self.Exporter(str(self.cache(job)), str(destination), data.get("stems", []),
                                   data["format"], mix_state=mix_state, export_mix=bool(data.get("mixdown")), mix_stem_names=available)
            files = []
            for name in data.get("stems", []):
                files.append(worker.export_stem(name))
            if data.get("mixdown"):
                files.append(worker.export_mixdown())
            archive = destination / "stems.zip"
            pending = destination / "pending.zip"
            with zipfile.ZipFile(pending, "x", zipfile.ZIP_STORED) as z:
                for path in files:
                    z.write(path, Path(path).name)
                    Path(path).unlink()
            pending.rename(archive)
            self._record_export(export_id, status="completed", message="导出完成",
                                url=f"/api/exports/{export_id}/download")
        except Exception as exc:
            logging.exception("Export failed")
            shutil.rmtree(self.data / "exports" / export_id, ignore_errors=True)
            self._record_export(export_id, status="failed", message=str(exc))


class Handler(BaseHTTPRequestHandler):
    server_version = "SoundSketch/1.0"

    @property
    def service(self):
        return self.server.service

    def log_message(self, fmt, *args):
        if getattr(self,'path','').split('?')[0] in ('/api/score-health','/api/workbench-health','/api/jobs') and self.command=='GET' and len(args)>1 and str(args[1])=='200':
            return
        logging.info(fmt, *args)

    def send_json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def read_json(self):
        size = int(self.headers.get("Content-Length", 0))
        if not 0 <= size <= 1024 * 1024:
            raise APIError("请求过大", 413)
        value = json.loads(self.rfile.read(size) or b"{}")
        # Validate before changing in-memory job state or publishing state.json.
        json.dumps(value, allow_nan=False)
        if not isinstance(value, dict):
            raise APIError("请求必须是 JSON 对象")
        return value

    def send_file(self, path, attachment=False, filename=None):
        if not path.is_file():
            raise APIError("文件不存在", 404)
        size = path.stat().st_size
        start, end, partial = 0, size - 1, False
        if self.headers.get("Range"):
            match = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers["Range"])
            if not match or not any(match.groups()):
                raise APIError("无效音频范围", 416)
            a, b = match.groups()
            start = int(a) if a else max(0, size - int(b))
            end = min(size - 1, int(b)) if a and b else size - 1
            if start > end or start >= size:
                raise APIError("音频范围超出文件", 416)
            partial = True
        self.send_response(206 if partial else 200)
        self.send_header("Content-Type", "text/javascript" if path.suffix == ".js" else (mimetypes.guess_type(str(path))[0] or "application/octet-stream"))
        self.send_header("Content-Length", str(end - start + 1))
        if path.suffix in (".html", ".js", ".css"):
            self.send_header("Cache-Control", "no-store")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("X-Content-Type-Options", "nosniff")
        if partial:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        if attachment:
            filename = filename or "sound-sketch-stems.zip"
            ascii_name = filename.encode("ascii", "ignore").decode() or "download"
            self.send_header("Content-Disposition", f'attachment; filename="{ascii_name}"; filename*=UTF-8\'\'{quote(filename)}')
        self.end_headers()
        if self.command == "HEAD":
            return
        with path.open("rb") as f:
            f.seek(start)
            left = end - start + 1
            while left:
                block = f.read(min(left, 65536))
                if not block:
                    break
                self.wfile.write(block)
                left -= len(block)

    def dispatch(self):
        if self.service.token is None:
            local = {"127.0.0.1", "localhost", "[::1]"}
            allowed = {f"{name}:{self.server.server_port}" for name in local}
            if self.headers.get("Host", "").lower() not in allowed:
                raise APIError("请使用启动窗口显示的本机地址", 403)
        parsed = urlsplit(self.path)
        path = unquote(parsed.path)
        query = parse_qs(parsed.query)
        if self.command not in {"GET", "HEAD"}:
            origin = self.headers.get("Origin")
            if origin and urlsplit(origin).netloc != self.headers.get("Host"):
                raise APIError("请通过同一服务地址打开页面", 403)
            if not origin and self.headers.get("X-Sound-Sketch") != "1":
                raise APIError("缺少本地写操作校验标记", 403)
            token = self.service.token
            if token and self.headers.get("X-Sound-Sketch-Token") != token:
                raise APIError("缺少或无效的访问令牌", 403)
        match = re.fullmatch(r"/api/scores/([a-f0-9]{32})", path)
        if match and self.command in {"GET", "DELETE"}:
            return self.send_json(score_bridge.observe(self.service, match.group(1), self.command == "DELETE"))
        if path == "/api/score-health" and self.command == "GET":
            try:
                peer = score_bridge.call("GET", "/api/workbench-health")
                ready = peer.get("app") == "Fretveil" and peer.get("peer") == self.server.server_port
            except ValueError:
                ready = False
            return self.send_json({"ready": ready})
        if path == "/api/workbench-health" and self.command == "GET":
            service = self.service
            idle = service.lifecycle.acquire(blocking=False)
            try:
                with service.lock:
                    busy = (not idle or any(j["status"] in ACTIVE for j in service.jobs.values())
                            or any(e["status"] == "exporting" for e in service.exports.values())
                            or any(c["status"] == "converting" for c in service.conversions.values()))
            finally:
                if idle:
                    service.lifecycle.release()
            return self.send_json(dict(app="Sound Sketch", peer=score_bridge.PORT, busy=busy))
        if path == "/api/capabilities" and self.command == "GET":
            return self.send_json(self.service.capabilities())
        if path == "/api/settings":
            if self.command == "GET":
                return self.send_json(self.service.settings)
            if self.command == "PUT":
                return self.send_json(self.service.set_settings(self.read_json()))
        if path == "/api/jobs":
            if self.command == "GET":
                with self.service.lock:
                    limit = max(1, min(200, int(query.get("limit", ["100"])[0])))
                    jobs = [_strip_peaks(job) for job in
                            sorted(self.service.jobs.values(), key=lambda job: job.get("created", 0), reverse=True)[:limit]]
                return self.send_json(jobs)
            if self.command == "POST":
                score = json.loads(query["score"][0]) if "score" in query else None
                job = self.service.submit(query.get("filename", ["audio.wav"])[0], query.get("model", ["htdemucs_6s"])[0],
                                          self.rfile, int(self.headers.get("Content-Length", 0)), score)
                return self.send_json(job, 201)
        if path == "/api/ncm/convert" and self.command == "POST":
            converted = self.service.convert_ncm(query.get("filename", ["audio.ncm"])[0], self.rfile,
                                                 int(self.headers.get("Content-Length", 0)))
            return self.send_json(converted, 201)
        match = re.fullmatch(r"/api/ncm/conversions/([a-f0-9]{32})/download", path)
        if match and self.command in {"GET", "HEAD"}:
            with self.service.lock:
                conversion = self.service.conversions.get(match.group(1))
            if not conversion:
                raise APIError("转换文件不存在，请重新转换", 404)
            return self.send_file(self.service.data / "conversions" / conversion["id"] / conversion["output"],
                                  attachment=True, filename=conversion["filename"])
        match = re.fullmatch(r"/api/jobs/([a-f0-9]{32})(?:/(.*))?", path)
        if match:
            identifier, action = match.groups()
            job = self.service.job(identifier)
            if self.command == "GET" and not action:
                return self.send_json(job)
            if self.command == "GET" and action == "peaks":
                return self.send_json(self.service.peaks(identifier))
            if self.command == "PUT" and action == "score-link":
                return self.send_json(score_bridge.select_version(self.service, job, self.read_json()))
            if self.command == "POST" and action == "score":
                return self.send_json(score_bridge.start(self.service, job, self.read_json()), 202)
            if self.command == "POST" and action == "cancel":
                return self.send_json(self.service.cancel(identifier))
            if self.command == "POST" and action == "retry":
                return self.send_json(self.service.retry(identifier))
            if self.command == "PUT" and action == "project":
                data = self.read_json()
                validate_mix(data, job)
                self.service.update(identifier, mix=data)
                return self.send_json(self.service.job(identifier))
            if self.command == "POST" and action == "exports":
                return self.send_json(self.service.start_export(identifier, self.read_json()), 202)
            if self.command in {"GET", "HEAD"} and action == "original":
                return self.send_file(self.service.playable_source(job))
            if self.command in {"GET", "HEAD"} and action and action.startswith("audio/"):
                name = action.split("/")[-1]
                if name not in {s["name"] for s in job["stems"]}:
                    raise APIError("音轨不存在", 404)
                return self.send_file(self.service.cache(job) / (name + ".flac"))
        match = re.fullmatch(r"/api/exports/([a-f0-9]{32})(/download)?", path)
        if match and self.command == "GET":
            identifier, download = match.groups()
            with self.service.lock:
                export = self.service.exports.get(identifier)
                if not export:
                    raise APIError("导出任务不存在", 404)
                result = dict(export)
            if download:
                if result["status"] != "completed":
                    raise APIError("导出尚未完成", 409)
                return self.send_file(self.service.data / "exports" / identifier / "stems.zip", True)
            return self.send_json(result)
        if path == "/api/diagnostics" and self.command == "GET":
            return self.send_json({"python": sys.version, "torch": self.service.torch.__version__,
                                   "cuda": self.service.torch.cuda.is_available(), "ffmpeg": bool(self.service.ffmpeg()),
                                   "device": self.service.engine.device_label, "jobs": len(self.service.jobs)})
        if path == "/api/data" and self.command == "DELETE":
            return self.send_json(self.service.clear_data())
        if self.command in {"GET", "HEAD"} and not path.startswith("/api/"):
            relative = "index.html" if path == "/" else path.lstrip("/")
            target = (ROOT / "public" / relative).resolve()
            if not target.is_relative_to((ROOT / "public").resolve()):
                raise APIError("路径无效", 403)
            return self.send_file(target)
        raise APIError("接口不存在", 404)

    def handle_request(self):
        try:
            if self.command in {"POST", "PUT", "DELETE"}:
                with self.service.lifecycle:
                    self.dispatch()
            else:
                self.dispatch()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except APIError as exc:
            self.send_json({"error": str(exc)}, exc.status)
        except (ValueError, TypeError, KeyError) as exc:
            self.send_json({"error": "请求格式无效: " + str(exc)}, 400)
        except Exception:
            logging.exception("Request failed")
            self.send_json({"error": "服务处理失败，请查看诊断日志"}, 500)

    do_GET = do_HEAD = do_POST = do_PUT = do_DELETE = handle_request


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    config = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    configured_engine = str(config.get("engineRoot", "")).strip()
    default_engine = configured_engine or str(ROOT.parent / "desktop_app")
    parser.add_argument("--engine-root", default=default_engine)
    parser.add_argument("--data-dir", default=str(ROOT / "data"))
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--allow-lan", action="store_true")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    if args.host not in {"127.0.0.1", "::1", "localhost"} and not args.allow_lan:
        parser.error("绑定非本机地址需要显式添加 --allow-lan；请勿将服务暴露到公网")
    data = Path(args.data_dir)
    data.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.FileHandler(data / "service.log", encoding="utf-8"), logging.StreamHandler()])
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    server.service = Service(data, Path(args.engine_root))
    if args.allow_lan:
        # A marker header alone is trivially forgeable on a shared network, so the
        # LAN mode additionally requires a per-run token handed out at startup.
        server.service.token = secrets.token_urlsafe(18)
        # The token travels in the URL fragment: fragments are never sent to the
        # server, so they stay out of service.log and any Referer header.
        suffix = f"#token={server.service.token}"
        print("WARNING: LAN mode allows trusted local-network devices to access and write data.", flush=True)
        print("WARNING: Open the URL below (it carries this run's access token); do not expose it publicly.", flush=True)
    else:
        suffix = ""
    print(f"Sound Sketch: http://{args.host}:{args.port}{suffix}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
