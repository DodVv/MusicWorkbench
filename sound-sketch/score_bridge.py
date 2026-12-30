"""Same-origin control channel. Only the server can select local filenames."""
import http.client
import json
import math
import os
import re
import time
from pathlib import Path

PORT = int(os.getenv("MW_SCORE_PORT", "0"))
SECRET = os.getenv("MW_SECRET")
TRACKS = {"guitar", "guitar_left", "guitar_right", "original"}


def available(job, track):
    if job["status"] != "completed" or track not in TRACKS:
        return False
    if track == "original":
        return job["model"] == "htdemucs_6s" and any(s["name"] == "guitar" for s in job["stems"])
    return any(s["name"] == track for s in job["stems"])


def call(method, path, data=None):
    if not SECRET or not PORT:
        raise ValueError("请重新打开 MusicWorkbench.exe")
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=12)
    try:
        body = None if data is None else json.dumps(data).encode()
        conn.request(method, path, body, {"Content-Type": "application/json", "X-Workbench": SECRET})
        response = conn.getresponse()
        result = json.load(response)
        if response.status == 404 and path.startswith("/api/status/"):
            return {"state":"error", "message":"谱面已移除或任务因服务重启中断，可复用当前吉他轨重新扒谱。"}
        if response.status >= 400:
            raise ValueError(result.get("detail") if isinstance(result.get("detail"), str)
                             else "谱面任务已过期或参数无效，请重新提交")
        return result
    except (OSError, http.client.HTTPException) as exc:
        raise ValueError("无法连接本机扒谱服务，请重新启动工作台") from exc
    finally:
        conn.close()


def submit(service, job, options):
    track = options.get("track")
    if not available(job, track):
        raise ValueError("请选已完成的吉他轨。四轨模型的其他轨含多种乐器。")
    source = service.playable_source(job)
    audio = service.cache(job) / (track + ".flac")
    if not source.is_file() or (track != "original" and not audio.is_file()):
        raise ValueError("源文件或音轨缓存缺失，请重新导入")
    payload = dict(job=job["id"], source=source.name, track=track, cache=audio.parent.name,
                   title=Path(job["name"]).stem[:80], bpm=options.get("bpm"), tuning=options["tuning"],
                   hand=options["hand"], capo=options["capo"], meter=options["meter"],
                   start=options["start"], end=options["end"], lead=options["lead"])
    return call("POST", "/api/workbench", payload)


def status(identifier, cancel=False):
    if not re.fullmatch("[a-f0-9]{32}", identifier):
        raise ValueError("无效任务")
    return call("DELETE" if cancel else "GET", f"/api/status/{identifier}")

TUNINGS = ("Standard", "Drop D", "Half step down", "Whole step down", "DADGAD", "Open G", "Open D")


def prepare(options, *, automatic=False):
    """Validate before enqueueing a potentially expensive separation."""
    if not isinstance(options, dict):
        raise ValueError("扒谱参数格式无效")
    track = "guitar" if automatic else options.get("track")
    if track not in TRACKS:
        raise ValueError("请选择吉他轨")
    lead = options.get("lead", False)
    if type(lead) is not bool:
        raise ValueError("请选择常规或电吉他单音 Solo 模式")
    tuning = options.get("tuning", "Standard")
    if tuning not in TUNINGS:
        raise ValueError("不支持该调弦方式")

    def number(key, label, low, high, default=None):
        value = options.get(key, default)
        if value is None and default is None:
            return None
        if type(value) is not int or not low <= value <= high:
            raise ValueError(f"{label}须为 {low} 到 {high} 的整数")
        return value

    capo = number("capo", "变调夹品位", 0, 12, 0)
    start, end = options.get("start", 0), options.get("end")
    if end is not None:
        if automatic or not all(type(v) in (int, float) and 0 <= v < 1e7 and math.isfinite(v) for v in (start, end)):
            raise ValueError("请先打开已分轨的录音，再选择 A–B 区间")
        if not 1-1e-7 <= end-start <= 1200+1e-7:
            raise ValueError("选区扒谱支持 1 秒至 20 分钟，请重新选择 A–B 区间")
    elif start != 0:
        raise ValueError("请选择完整的 A–B 区间")
    return dict(track=track, start=start, end=end, lead=lead, tuning=tuning, capo=capo, meter=number("meter", "每小节拍数", 2, 12, 4),
                bpm=number("bpm", "速度", 35, 240), hand=number("hand", "把位", 1, 24-capo))


def remember(service, job, record):
    # Replace rather than mutate the record. Persisted job snapshots share nested references.
    service.update(job["id"], scores={**job.get("scores", {}), record["track"]: record})


def start(service, job, options, *, automatic=False):
    """Submit once under Service.lifecycle; each server can run without an open browser."""
    params = prepare(options, automatic=automatic)
    previous = job.get("scores", {}).get(params["track"], {})
    if job["status"] != "completed":
        raise ValueError("请先完成分轨")
    if params["end"] is not None and params["end"] > job["duration"] + .001:
        raise ValueError("选区超出了录音时长")
    if automatic and previous.get("phase") != "waiting":
        # Another tab may have submitted the track just as separation finished.
        return {"id": previous.get("id"), "existing": True}
    if previous.get("phase") == "working":
        observed = status(previous["id"])
        if observed["state"] in {"working", "cancelling"}:
            return {"id": previous["id"], "existing": True}
        if observed["state"] == "done":
            previous = dict(previous, phase="done")
    prior = previous.get("id") if previous.get("phase") == "done" else previous.get("previous")
    record = dict(params, phase="sending", previous=prior, stamp=time.time())
    remember(service, job, record)
    try:
        result = submit(service, job, params)
    except Exception as exc:
        remember(service, job, dict(record, phase="failed", error=str(exc)))
        raise
    remember(service, job, dict(record, phase="working", id=result["id"]))
    return result


def observe(service, identifier, cancel=False):
    result = status(identifier, cancel)
    state = result.get("state")
    if state not in {"cancelled", "done", "error"}:
        return result
    with service.lifecycle:
        with service.lock:
            match = next(((dict(job), record) for job in service.jobs.values()
                          for record in job.get("scores", {}).values()
                          if record.get("id") == identifier and record["phase"] == "working"), None)
        if match:
            job, record = match
            phase = "failed" if state == "error" else state
            if phase == "done":
                try:
                    meta = call("GET", "/api/workbench/projects/" + identifier)
                    if meta["job"] == job["id"] and meta["track"] == record["track"]:
                        result["inputPeakDb"] = meta.get("inputPeakDb")
                except ValueError:
                    pass  # Diagnostic information must never invalidate a completed score.
            remember(service, job, dict(record, phase=phase, inputPeakDb=result.get("inputPeakDb"),
                                       error=result.get("message", "") if phase == "failed" else ""))
    return result


def select_version(service, job, options):
    """Remember the last explicitly opened version only for its original stem."""
    identifier, track = options.get("id"), options.get("track")
    if (not isinstance(identifier,str) or not re.fullmatch("[a-f0-9]{32}",identifier)
            or not available(job, track)):
        raise ValueError("请检查作品和吉他轨")
    current = job.get("scores", {}).get(track, {})
    if current.get("phase") in {"sending", "working", "waiting"}:
        raise ValueError("此轨正在扒谱，完成后可从谱库打开其他版本")
    linked = call("GET", "/api/workbench/projects/" + identifier)
    if linked["job"] != job["id"] or linked["track"] != track:
        raise ValueError("谱面不属于当前作品和音轨")
    if current.get("id") == identifier and current.get("phase") == "done":
        return current
    start = linked.pop("start")
    length = linked.pop("duration")
    end = linked.pop("end") or (start+length if start or length < job["duration"]-.12 else None)
    prior = current.get("id") if current.get("phase") == "done" else current.get("previous")
    record = dict(linked, phase="done", id=identifier, start=start, end=end,
                  previous=prior if prior != identifier else None, stamp=time.time())
    remember(service, job, record)
    return record
