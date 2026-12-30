"""
分离引擎 - 封装 Demucs v4 htdemucs_6s 模型

核心职责：
1. 加载 Demucs 6-stem 模型（vocals / drums / bass / guitar / piano / other），
   自动选择 CUDA GPU（有则快 10-20 倍），无独显回退 CPU
2. 执行音频分离，将 piano 合并进 other，对外输出标准 5 轨
3. 结果缓存：以输入文件的 SHA256 为指纹写 manifest.json，
   同一文件再次导入时直接复用历史分轨，不重复推理（CPU 上可省 3-10 分钟）
4. 分轨落盘为 FLAC（无损压缩，体积约为 WAV 的 40-50%，云端存储成本同步减半）
5. 吉他声像分离（实验性）：对立体声吉他轨做 STFT 方位角掩蔽，拆出左/右两路
   ⚠️ 这是"声像分离"而非真正的音源分离，局限性见 _separate_dual_guitars 注释

数据流：
    输入音频 → soundfile/ffmpeg 解码 → 重采样到 44.1kHz 立体声
    → Demucs 推理 → 6 轨 → piano 并入 other → 5 轨
    → 写 FLAC + manifest.json → （可选）吉他声像分离
"""

import os
import json
import time
import shutil
import hashlib
import subprocess
import tempfile
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import torch
import torchaudio
import soundfile as sf
import numpy as np
from demucs.pretrained import REMOTE_ROOT
from demucs.repo import BagOnlyRepo, LocalRepo
from demucs.apply import apply_model

# 分轨文件统一使用 FLAC：无损、体积小，soundfile 原生支持读写
STEM_EXT = ".flac"
# 缓存清单文件名，存放在每首歌的 .separated_xxx 输出目录里
MANIFEST_NAME = "manifest.json"


WEIGHTS = {
    "htdemucs_6s": ["5c90dfd2-34c22ccb.th"],
    "htdemucs": ["955717e8-8726e21a.th"],
    "htdemucs_ft": ["f7e0c4bc-ba3fe64a.th", "d12395a8-e57c48e6.th",
                     "92cfc3b6-ef3bcb9c.th", "04573f0d-f3cf25b2.th"],
}
FIVE_TRACK_SHA256 = "34c22ccb381c6f9fdbf324f04e1e2fe21aaaf293f5ded163a162697ff9a02ddd"
DEFAULT_HUB = Path(__file__).resolve().parents[2] / "runtime/torch/hub"


def missing_weights(model_name, hub=None):
    return [name for name in WEIGHTS[model_name]
            if not (Path(hub or DEFAULT_HUB) / "checkpoints" / name).is_file()]


class SeparationCancelled(Exception):
    """Raised at safe checkpoints when a queued separation is cancelled."""


def _file_fingerprint(path, chunk_size=1 << 20):
    """计算文件 SHA256 指纹（分块读取，86MB 的文件也只需零点几秒）。

    用完整内容哈希而不是 文件名+大小，避免用户改文件内容后命中错误缓存。
    """
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


@lru_cache(maxsize=16)
def _cached_digest(path, size, mtime_ns, ctime_ns):
    # UI cache only. Loading the five-stem model always performs a fresh check.
    return _file_fingerprint(path)


def file_status(path, expected):
    try:
        info = path.stat()
        value = _cached_digest(path, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
        return "ready" if value.startswith(expected) else "invalid"
    except FileNotFoundError:
        return "missing"
    except OSError:
        return "unreadable"


def model_health(hub=None):
    folder = Path(hub or DEFAULT_HUB) / "checkpoints"
    result = {}
    for model, names in WEIGHTS.items():
        states = {}
        for name in names:
            check = FIVE_TRACK_SHA256 if model == "htdemucs_6s" else Path(name).stem.split("-")[-1]
            states[name] = file_status(folder / name, check)
        result[model] = states
    return result


def _find_ffmpeg():
    """定位 ffmpeg：优先 PATH，其次 FFMPEG_PATH 环境变量（运行期读取，改后无需重启）。"""
    from_env = os.environ.get("FFMPEG_PATH", "")
    if shutil.which("ffmpeg"):
        return shutil.which("ffmpeg")
    return from_env if from_env and os.path.exists(from_env) else None


class SeparationEngine:
    """音频分离引擎（Demucs 封装 + 缓存 + 声像分离）"""

    def __init__(self, model_name="htdemucs_6s", device_preference="auto",
                 model_cache_dir=None):
        self.model_name = model_name
        self.model = None
        self.samplerate = 44100
        self.device_preference = device_preference
        self.model_cache_dir = model_cache_dir
        self.device = self._resolve_device(device_preference)
        self._load_time = 0

    @staticmethod
    def _resolve_device(preference):
        if preference == "cuda" and torch.cuda.is_available():
            return "cuda"
        if preference == "auto" and torch.cuda.is_available():
            return "cuda"
        return "cpu"

    def configure(self, *, model_name=None, device_preference=None,
                  model_cache_dir=None):
        """Apply idle-time settings and unload a stale model if needed."""
        new_model = model_name if model_name is not None else self.model_name
        new_preference = (device_preference if device_preference is not None
                          else self.device_preference)
        new_cache_dir = model_cache_dir if model_cache_dir is not None else self.model_cache_dir
        new_device = self._resolve_device(new_preference)
        changed = (new_model != self.model_name or new_device != self.device or
                   new_cache_dir != self.model_cache_dir)
        self.model_name = new_model
        self.device_preference = new_preference
        self.device = new_device
        self.model_cache_dir = new_cache_dir
        if changed and self.model is not None:
            self.model = None
            if torch.cuda.is_available():
                torch.cuda.empty_cache()

    # ------------------------------------------------------------------
    # 模型管理
    # ------------------------------------------------------------------

    def load_model(self):
        """从本地模型目录加载 Demucs"""
        hub = Path(self.model_cache_dir or DEFAULT_HUB)
        missing = missing_weights(self.model_name, hub)
        if missing:
            raise RuntimeError(f"缺少本地模型 {', '.join(missing)}。请检查 {hub / 'checkpoints'}，或选择已有吉他轨。")
        t0 = time.time()
        print(f"加载模型 {self.model_name} ...")
        if self.model_name == "htdemucs_6s":
            checkpoint = hub / "checkpoints" / WEIGHTS[self.model_name][0]
            if _file_fingerprint(checkpoint) != FIVE_TRACK_SHA256:
                raise RuntimeError("五轨模型校验失败，请检查模型文件是否完整。")
        repo = BagOnlyRepo(REMOTE_ROOT, LocalRepo(hub / "checkpoints"))
        model = repo.get_model(self.model_name)
        self.model = model.eval().to(self.device)
        self.samplerate = self.model.samplerate
        self._load_time = time.time() - t0
        print(f"模型加载完成: {self._load_time:.1f} 秒, device={self.device}")
        return True

    def is_loaded(self):
        return self.model is not None

    @property
    def load_time(self):
        return self._load_time

    @property
    def device_label(self):
        """给 UI 展示用的设备描述"""
        if self.device == "cuda":
            return f"GPU ({torch.cuda.get_device_name(0)})"
        return "CPU"

    # ------------------------------------------------------------------
    # 缓存
    # ------------------------------------------------------------------

    def find_cache(self, input_path, output_dir):
        """检查输出目录里是否有与输入文件匹配的缓存。

        命中条件：manifest.json 存在 且 记录的文件指纹与当前输入文件一致。
        返回 manifest 字典（未命中返回 None）。
        """
        manifest_path = os.path.join(output_dir, MANIFEST_NAME)
        if not os.path.exists(manifest_path):
            return None
        try:
            with open(manifest_path, "r", encoding="utf-8") as f:
                manifest = json.load(f)
            if (not isinstance(manifest, dict) or not isinstance(manifest.get("stems"), list)
                    or not manifest["stems"] or not manifest.get("samplerate")
                    or not set(manifest["stems"]) <= {"vocals","bass","other","drums","guitar"}):
                return None
            if manifest.get("fingerprint") != _file_fingerprint(input_path):
                return None  # 文件内容变了，缓存作废
            if manifest.get("model") != self.model_name:
                return None  # 切换模型后不能复用旧模型的分轨
            names = list(manifest["stems"])
            if manifest.get("pan_guitar"):
                names += ["guitar_left", "guitar_right"]
            lengths = []
            for name in names:
                info = sf.info(Path(output_dir) / (name + STEM_EXT))
                if not info.frames or info.samplerate != manifest["samplerate"]:
                    return None
                lengths.append(info.frames)
            return manifest if max(lengths) == min(lengths) else None
        except (ValueError, TypeError, OSError, RuntimeError):
            return None

    def load_from_cache(self, output_dir, manifest):
        """从缓存目录加载历史分轨，返回结构与 separate() 完全一致。

        elapsed 取 manifest 里记录的原始推理耗时，由 UI 决定如何展示；
        调用方可通过返回字典另行标记 cached=True。
        """
        sr = manifest.get("samplerate", self.samplerate)
        stems = {}
        for name in manifest["stems"]:
            data, sr = sf.read(os.path.join(output_dir, name + STEM_EXT), dtype="float32")
            # sf.read 返回 [samples, channels]，转成 torch 的 [channels, samples]
            wav = torch.from_numpy(data.T if data.ndim > 1 else data[np.newaxis, :])
            stems[name] = wav

        # 声像吉他结果（若当时做过）
        guitar_result = None
        pan_info = manifest.get("pan_guitar")
        if pan_info:
            left_path = os.path.join(output_dir, "guitar_left" + STEM_EXT)
            right_path = os.path.join(output_dir, "guitar_right" + STEM_EXT)
            if os.path.exists(left_path) and os.path.exists(right_path):
                left_data, _ = sf.read(left_path, dtype="float32")
                right_data, _ = sf.read(right_path, dtype="float32")
                guitar_result = {
                    "left": torch.from_numpy(left_data),
                    "right": torch.from_numpy(right_data),
                    **pan_info,
                }

        source_names = manifest["stems"]
        return stems, source_names, sr, manifest.get("elapsed", 0.0), guitar_result

    def _write_manifest(self, input_path, output_dir, source_names, sr,
                        elapsed, guitar_result):
        """分离成功后写缓存清单"""
        manifest = {
            "fingerprint": _file_fingerprint(input_path),
            "source_file": os.path.abspath(input_path),
            "model": self.model_name,
            "device": self.device,
            "samplerate": sr,
            "elapsed": round(elapsed, 2),
            "stems": source_names,
            "pan_guitar": (
                {
                    "suitable": guitar_result["suitable"],
                    "left_ratio": guitar_result["left_ratio"],
                    "right_ratio": guitar_result["right_ratio"],
                    "center_ratio": guitar_result["center_ratio"],
                }
                if guitar_result else None
            ),
            "created_at": datetime.now().isoformat(timespec="seconds"),
        }
        temporary = Path(output_dir) / "manifest.tmp"
        temporary.write_text(json.dumps(manifest, ensure_ascii=False, allow_nan=False), encoding="utf8")
        temporary.replace(Path(output_dir) / MANIFEST_NAME)

    # ------------------------------------------------------------------
    # 音频解码
    # ------------------------------------------------------------------

    def _decode_audio(self, input_path, output_dir):
        """解码输入音频为 float32 numpy 数组。

        先用 soundfile（支持 wav/flac/ogg 等）；失败（如某些 m4a/aac）
        再调 ffmpeg 转码成临时 wav 兜底。
        """
        try:
            if Path(input_path).suffix.lower() in {".mp4", ".mov", ".mkv", ".webm", ".m4v"}:
                raise ValueError("视频使用 FFmpeg 精确对齐")
            return sf.read(input_path, dtype="float32")
        except Exception as e:
            ffmpeg = _find_ffmpeg()
            if not ffmpeg:
                raise RuntimeError(
                    f"无法解码音频文件: {input_path}\n"
                    f"soundfile 错误: {e}\n"
                    f"且未找到 ffmpeg（请安装 ffmpeg 并加入 PATH）"
                )
            handle = tempfile.NamedTemporaryFile(
                prefix="audio_separator_", suffix=".wav",
                dir=os.path.dirname(output_dir), delete=False,
            )
            temp_wav = handle.name
            handle.close()
            try:
                result = subprocess.run(
                    [ffmpeg, "-nostdin", "-y", "-v", "error", "-protocol_whitelist", "file",
                     "-i", input_path, "-map", "0:a:0", "-vn",
                     "-af", "aresample=async=1:first_pts=0", "-c:a", "pcm_f32le", "-ac", "2", "-ar", str(self.samplerate), temp_wav],
                    capture_output=True, text=True, encoding="utf8", errors="replace", timeout=300
                )
                if result.returncode != 0:
                    raise RuntimeError(
                        f"无法解码音频文件: {input_path}\n"
                        f"soundfile 错误: {e}\n"
                        f"ffmpeg 错误: {result.stderr[:200]}"
                    )
                return sf.read(temp_wav, dtype="float32")
            finally:
                if os.path.exists(temp_wav):
                    os.remove(temp_wav)

    # ------------------------------------------------------------------
    # 主流程：分离
    # ------------------------------------------------------------------

    def import_guitar(self, input_path, output_dir, is_cancelled):
        """Convert a user-selected guitar recording without invoking Demucs."""
        folder = Path(output_dir)
        folder.mkdir(exist_ok=True, parents=True)
        (folder / MANIFEST_NAME).unlink(missing_ok=True)
        ffmpeg = _find_ffmpeg()
        if not ffmpeg:
            raise RuntimeError("缺少 FFmpeg")
        target = folder / "guitar.flac"
        with tempfile.TemporaryDirectory(dir=folder) as working:
            temporary = Path(working) / target.name
            command = [ffmpeg, "-v", "error", "-nostdin", "-protocol_whitelist", "file",
                       "-i", str(input_path), "-map", "0:a:0", "-vn", "-af",
                       "aresample=async=1:first_pts=0", "-ac", "2", "-ar", "44100",
                       "-sample_fmt", "s32", "-t", "1201", str(temporary)]
            with subprocess.Popen(command, stderr=subprocess.DEVNULL) as proc:
                while proc.poll() is None:
                    if is_cancelled():
                        proc.terminate()
                        raise SeparationCancelled()
                    time.sleep(.05)
                if proc.returncode:
                    raise ValueError("无法解码，请选择有声音的音频或视频文件")
            if not 1 <= sf.info(temporary).duration <= 1200:
                raise ValueError("吉他直通支持 1 秒到 20 分钟的录音")
            temporary.replace(target)
        self._write_manifest(str(input_path), str(output_dir), ["guitar"], 44100, 0., None)
        return {}, ["guitar"], 44100, 0., None

    def separate(self, input_path, output_dir, skip_dual_guitar=False,
                 is_cancelled=None, progress=None):
        """分离音频文件。

        返回: (stems_dict, source_names, sr, elapsed, guitar_result)
          stems_dict: {轨名: tensor[2, samples]}
          guitar_result: 声像分离结果字典 或 None

        注意：本方法不做缓存判断，缓存逻辑在 worker 层
        （find_cache / load_from_cache）完成，职责分离。
        """
        if not self.is_loaded():
            raise RuntimeError("模型未加载，请先调用 load_model()")
        if not os.path.exists(input_path):
            raise FileNotFoundError(f"音频文件不存在: {input_path}")

        def check_cancelled():
            if is_cancelled and is_cancelled():
                raise SeparationCancelled("任务已取消")

        check_cancelled()
        directory = Path(output_dir)
        directory.mkdir(exist_ok=True, parents=True)
        if not any(directory.iterdir()):
            (directory / ".workbench-cache").touch()
        (directory / MANIFEST_NAME).unlink(missing_ok=True)
        # ---- 1. 解码 ----
        data, sr = self._decode_audio(input_path, output_dir)
        wav = torch.from_numpy(data.T if data.ndim > 1 else data[np.newaxis, :])

        # ---- 2. 重采样到模型采样率（htdemucs 固定 44.1kHz）----
        wav = wav.to(self.device)
        if sr != self.samplerate:
            resampler = torchaudio.transforms.Resample(sr, self.samplerate).to(self.device)
            wav = resampler(wav)
            sr = self.samplerate

        # ---- 3. 规范为立体声（模型只接受双声道输入）----
        if wav.shape[0] == 1:
            wav = wav.repeat(2, 1)
        elif wav.shape[0] > 2:
            # 通用多声道文件没有可靠的声道布局元数据；先全声道下混，
            # 比丢弃中置/环绕声道更符合用户导入内容的预期。
            mono = wav.mean(dim=0, keepdim=True)
            wav = mono.repeat(2, 1)

        # ---- 4. Match demucs.api.Separator's per-recording normalization. ----
        if wav.shape[-1] < 2:
            raise ValueError("音频太短，无法分轨")
        reference = wav.mean(dim=0)
        scale, mean = torch.std_mean(reference)
        del reference
        # Opposite-phase channels may cancel in mono even when both are audible.
        if scale < 1e-8:
            scale = wav.std()
        if not torch.isfinite(scale) or not torch.isfinite(mean) or scale < 1e-8:
            raise ValueError("录音没有有效声音，请检查音量和文件格式")
        scale += 1e-8
        wav = wav.sub(mean).div_(scale)
        length = wav.shape[-1]
        check_cancelled()

        def on_segment(info):
            check_cancelled()
            if progress and info.get("state") == "start":
                index = info.get("model_idx_in_bag", 0)
                count = max(1, info.get("models", 1))
                fraction = min(1., info.get("segment_offset", 0) / length)
                progress(f"{self.device_label} 分轨中 · 约 {min(99, int(100 * (index + fraction) / count))}%")

        t0 = time.time()
        print(f"开始分离 ({self.device}) ...")
        with torch.no_grad():
            sources = apply_model(self.model, wav.unsqueeze(0),
                                  device=self.device, split=True, overlap=0.25,
                                  callback=on_segment)[0]
            sources.mul_(scale.to(sources.device)).add_(mean.to(sources.device))
        elapsed = time.time() - t0
        check_cancelled()
        if progress:
            progress("正在写入无损音轨…")

        # ---- 5. 6 轨 → 5 轨：piano 能量并入 other ----
        source_names = list(self.model.sources)
        # A slice for every stem shares the model's backing store. Avoid an
        # advanced-index copy of five full-length stereo tracks at the peak.
        stems = {name: sources[i].cpu() for i, name in enumerate(source_names)}
        del sources, wav, data
        if "piano" in stems:
            stems["other"].add_(stems.pop("piano"))
            source_names.remove("piano")

        # ---- 6. 落盘 FLAC（PCM_24：接近原始精度，体积只有 WAV 的一半左右）----
        os.makedirs(output_dir, exist_ok=True)
        for name, tensor in stems.items():
            check_cancelled()
            path = os.path.join(output_dir, name + STEM_EXT)
            sf.write(path, tensor.numpy().T, sr, format="FLAC", subtype="PCM_24")

        # ---- 7. 吉他声像分离（实验性）----
        guitar_result = None
        if not skip_dual_guitar and "guitar" in source_names:
            check_cancelled()
            if progress:
                progress("正在生成实验性声像 L / R…")
            guitar_result = self._separate_dual_guitars(stems["guitar"], sr, output_dir,
                                                         check_cancelled, progress)

        # ---- 8. 写缓存清单（必须在全部分轨写完之后）----
        check_cancelled()
        self._write_manifest(input_path, output_dir, source_names, sr,
                             elapsed, guitar_result)

        realtime_ratio = (length / sr) / elapsed if elapsed > 0 else 0
        print(f"分离完成: {elapsed:.1f} 秒, 实时率 {realtime_ratio:.2f}x")

        return stems, source_names, sr, elapsed, guitar_result

    # ------------------------------------------------------------------
    # 吉他声像分离（实验性）
    # ------------------------------------------------------------------

    def _separate_dual_guitars(self, guitar_wav, sr, output_dir, check_cancelled=None, progress=None):
        """STFT 方位角掩蔽：把立体声吉他轨按声像拆成左/右两路。

        原理：
          1. 对 L/R 两声道分别做 STFT
          2. 每个时频 bin 计算方位角 pan = (|R|² − |L|²) / (|L|² + |R|² + ε)
          3. 构造软掩蔽 M_left = (1−pan)/2, M_right = (1+pan)/2 作用于 Mid 信号
          4. ISTFT 还原成时域

        ⚠️ 已知局限（这不是真正的音源分离）：
          - 任何与吉他摆位重叠的乐器（镲片、键盘、和声）会被一起切走
          - 左右各取一半能量会损失混响与立体声宽度，听感偏干
          - 准入检测只能说明"能量偏左/偏右"，无法证明"确实有两把吉他"
        因此 UI 上命名为"声像 L/R"而非"吉他 1/2"，并标注实验性。
        若要真正的双吉他源分离，需换 BS-RoFormer 系吉他专用模型（远期）。

        返回: dict(left, right, suitable, left_ratio, right_ratio, center_ratio)
              非立体声输入返回 None。
        """
        if guitar_wav.shape[0] != 2 or guitar_wav.shape[-1] <= 1024:
            print("吉他轨不是立体声，无法做声像分离")
            return None

        size = guitar_wav.shape[-1]
        n_fft, hop = 2048, 512
        window = torch.hann_window(n_fft, device=guitar_wav.device, dtype=guitar_wav.dtype)
        chunk = hop * 1024
        t0 = time.time()
        left_g, right_g = (guitar_wav.new_empty(size) for _ in range(2))
        valid_count = left_count = right_count = center_count = 0

        def channels(first, stop):
            # Centre the STFT on the same hop grid as a whole-file transform.
            # The margin supplies the complete analysis/synthesis neighbourhood
            # of each emitted sample. Only the actual file ends use reflection.
            start, end = max(0, first - n_fft), min(size, stop + n_fft)
            params = dict(n_fft=n_fft, hop_length=hop, window=window)
            left, right = torch.stft(guitar_wav[:,start:end], return_complex=True, **params)
            power_l, power_r = left.abs().square_(), right.abs().square_()
            total = power_l + power_r
            pan = (power_r - power_l) / (total + 1e-8)
            # Count each global time bin once, including an exact final boundary.
            i = (first-start)//hop
            j = (stop-start)//hop if stop < size else pan.shape[-1]
            valid = pan[:, i:j][total[:, i:j] > .01]
            counts = (valid.numel(), int((valid < -.2).sum()), int((valid > .2).sum()),
                      int((valid.abs() < .1).sum()))
            mid = (left + right) * .5
            for dest, mask in ((left_g, (1-pan)*.5), (right_g, (1+pan)*.5)):
                audio = torch.istft(mid * mask, length=end-start, **params)
                dest[first:stop] = audio[first-start:stop-start]
            return counts

        for first in range(0, size, chunk):
            if check_cancelled:
                check_cancelled()
            if progress and size > chunk:
                progress(f"实验性声像 L / R · {int(100*first/size)}%")
            counts = channels(first, min(size,first+chunk))
            valid_count += counts[0]
            left_count += counts[1]
            right_count += counts[2]
            center_count += counts[3]
        if not valid_count:
            return None
        left_ratio, right_ratio, center_ratio = (v/valid_count for v in (left_count,right_count,center_count))
        suitable = left_ratio > .15 and right_ratio > .15 and center_ratio < .5
        pan_time = time.time() - t0
        if check_cancelled:
            check_cancelled()

        sf.write(os.path.join(output_dir, "guitar_left" + STEM_EXT),
                 left_g.numpy(), sr, format="FLAC", subtype="PCM_24")
        sf.write(os.path.join(output_dir, "guitar_right" + STEM_EXT),
                 right_g.numpy(), sr, format="FLAC", subtype="PCM_24")

        print(f"吉他声像分离: {'声像分布适合' if suitable else '声像分布一般'} "
              f"(左{left_ratio*100:.0f}% 右{right_ratio*100:.0f}% 中{center_ratio*100:.0f}%) "
              f"耗时 {pan_time:.1f} 秒")

        return {
            "left": left_g,
            "right": right_g,
            "suitable": suitable,
            "left_ratio": left_ratio,
            "right_ratio": right_ratio,
            "center_ratio": center_ratio,
        }
