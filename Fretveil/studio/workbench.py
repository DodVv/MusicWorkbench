"""Private loopback import of one selected stem with its original reference media."""
import json
import os
import re
from pathlib import Path
import secrets
import shutil
import subprocess
from typing import Literal
from uuid import uuid4

from fastapi import Header, HTTPException
from pydantic import BaseModel, Field

from .media import SUFFIXES, probe
from .pipeline import TUNINGS, analyze


class Selection(BaseModel):
    job: str = Field(pattern=r"^[0-9a-f]{32}$")
    cache: str = Field(pattern=r"^[0-9a-f]{64}_(htdemucs_6s|direct)$")
    source: str = Field(pattern=r"^[a-zA-Z0-9_-]+\.[a-zA-Z0-9]+$")
    title: str = Field(max_length=80)
    track: Literal["guitar", "guitar_left", "guitar_right", "original"]
    bpm: int | None = Field(default=None, ge=35, le=240)
    start: float = Field(default=0, ge=0, allow_inf_nan=False)
    end: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    lead: bool = False
    tuning: str = "Standard"
    meter: int = Field(default=4, ge=2, le=12)
    capo: int = Field(default=0, ge=0, le=12)
    hand: int | None = Field(default=None, ge=1, le=24)


def bind(app, projects, submit):
    secret = os.getenv("MW_SECRET")
    if not secret:
        return
    sketch = Path(os.environ["MW_ROOT"]) / "sketch"

    @app.get("/api/workbench/projects/{key}")
    def summary(key: str, x_workbench: str = Header("")):
        if not secrets.compare_digest(secret, x_workbench):
            raise HTTPException(403, "仅供本机工作台使用")
        if not re.fullmatch("[a-f0-9]{32}", key):
            raise HTTPException(400, "无效谱面编号")
        try:
            song = json.loads((projects / key / "song.json").read_text("utf8"))
        except (OSError, ValueError) as exc:
            raise HTTPException(404, "找不到该版本，请刷新谱库") from exc
        origin = song.get("workbench")
        if not origin:
            raise HTTPException(400, "该谱面没有关联的工作台录音")
        return dict(job=origin["job"], track=origin["track"], title=song["title"],
                    duration=song["duration"], start=song.get("clipStart",0), end=origin.get("end"),
                    bpm=origin.get("requestedBpm"), tuning=song.get("tuningName","Standard"),
                    hand=song.get("hand"), capo=song.get("capo",0), meter=song.get("meter",4),
                    lead="soloAnalysis" in song, inputPeakDb=song.get("inputPeakDb"))

    @app.post("/api/workbench")
    def receive(selection: Selection, x_workbench: str = Header("")):
        if not secrets.compare_digest(secret, x_workbench):
            raise HTTPException(403, "仅供本机工作台使用")
        if selection.tuning not in TUNINGS or (selection.hand or 0) + selection.capo > 24:
            raise HTTPException(400, "请检查调弦、变调夹与把位")
        if (selection.end is None and selection.start) or (selection.end is not None and
                not 1-1e-7 <= selection.end-selection.start <= 1200+1e-7):
            raise HTTPException(400, "请在录音中选择 1 秒至 20 分钟的区间")
        src = sketch / "jobs" / selection.job / selection.source
        audio = sketch / "cache" / selection.cache / (selection.track + ".flac")
        direct = selection.track == "original"
        if src.suffix.lower() not in SUFFIXES or not src.is_file() or (not direct and not audio.is_file()):
            raise HTTPException(400, "请重新导入源文件和吉他轨")
        folder = projects / uuid4().hex
        folder.mkdir()
        original = folder / ("recording" + src.suffix)
        selected = folder / "input-track.flac"
        try:
            # A snapshot survives cache eviction. Both data directories are on E:.
            pairs = [(src, original)]
            if not direct:
                pairs.append((audio, selected))
            for source, target in pairs:
                try:
                    os.link(source, target)
                except OSError:
                    shutil.copyfile(source, target)
        except OSError as exc:
            shutil.rmtree(folder, ignore_errors=True)
            raise HTTPException(507, "素材快照失败，请检查磁盘空间和缓存") from exc

        def process(report):
            report(.001, "正在准备吉他轨")
            wav = folder / "guitar1.wav"
            seek, length, excerpt = [], [], ""
            if selection.end is not None:
                seek = ["-ss", f"{selection.start:.6f}"]
                length = ["-t", f"{selection.end-selection.start:.6f}"]
                excerpt = f" · {selection.start:.2f}–{selection.end:.2f}s"
            filters = []
            if direct:
                probe(original, start=selection.start, end=selection.end)
                filters = ["-af", "aresample=async=1:first_pts=0", "-ar", "44100", "-ac", "2"]
            subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-protocol_whitelist", "file",
                            *seek, "-i", str(original if direct else selected), *length,
                            "-map", "0:a:0", "-vn", *filters, "-c:a", "pcm_s24le", str(wav)],
                           check=True, timeout=300)
            if not direct:
                selected.unlink()
            experimental = selection.track in ("guitar_left","guitar_right")
            label = {"original":"原录音直通", "guitar": "吉他", "guitar_left": "声像 L · 实验性",
                     "guitar_right": "声像 R · 实验性"}[selection.track]
            if selection.lead:
                excerpt += " · 单音 Solo"
            origin = dict(job=selection.job, track=selection.track, experimental=experimental,
                          label=label, requestedBpm=selection.bpm, end=selection.end)
            def score_progress(value, message):
                # Normal workbench uploads defer the final video render.
                report(min(.99, value/.59), message)

            analyze(original, folder, title=f"{selection.title} · {label}{excerpt}",
                    start=selection.start, end=selection.end, lead=selection.lead,
                    report=score_progress, bpm=selection.bpm, mode="solo", origin=origin,
                    tuning=selection.tuning, meter=selection.meter, capo=selection.capo, hand=selection.hand)

        return submit(folder, process)
