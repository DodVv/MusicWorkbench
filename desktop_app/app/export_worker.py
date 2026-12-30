"""Background export of separated stems and the current mix."""

import os
import subprocess
import traceback
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf
from .separation_engine import _find_ffmpeg
STEM_EXTS = (".flac", ".wav")

class ExportWorker:
    """Writes files away from the UI thread; input files are never modified."""

    def __init__(self, source_dir, destination, stem_names, file_format,
                 mix_state=None, export_mix=False, mix_stem_names=None):

        self.source_dir = source_dir
        self.destination = destination
        self.stem_names = stem_names
        self.file_format = file_format.lower()
        self.mix_state = mix_state or {}
        self.export_mix = export_mix
        self.mix_stem_names = mix_stem_names or stem_names


    def _source_path(self, name):
        for ext in STEM_EXTS:
            path = os.path.join(self.source_dir, name + ext)
            if os.path.exists(path):
                return path
        raise FileNotFoundError(f"找不到分轨文件: {name}")

    def _write_audio(self, name, data, samplerate):
        # Encode in the destination filesystem. Windows rename is atomic and
        # fails on collision. Reserve no public filename until encoding succeeds.
        directory = Path(self.destination)
        with tempfile.TemporaryDirectory(dir=directory) as working:
            encoded = Path(working) / ("encoded." + self.file_format)
            if self.file_format == "mp3":
                ffmpeg = _find_ffmpeg()
                if not ffmpeg:
                    raise RuntimeError("导出 MP3 需要 ffmpeg")
                wav = Path(working) / "input.wav"
                sf.write(wav, data, samplerate, subtype="PCM_24")
                result = subprocess.run(
                    [ffmpeg, "-nostdin", "-v", "error", "-i", wav, "-codec:a",
                     "libmp3lame", "-q:a", "2", encoded], capture_output=True)
                if result.returncode:
                    raise RuntimeError(result.stderr.decode("utf8", "replace")[-300:])
            else:
                sf.write(encoded, data, samplerate, subtype="PCM_24")
            for index in range(1, 10001):
                suffix = "" if index == 1 else f" ({index})"
                target = directory / f"{name}{suffix}.{self.file_format}"
                try:
                    if os.name == "nt":
                        encoded.rename(target)
                    else:
                        os.link(encoded, target)
                    return str(target)
                except FileExistsError:
                    continue
            raise FileExistsError("导出目录重名文件过多，请另选目录")

    def export_stem(self, name):
        """Export one named stem through the worker's public API."""
        data, samplerate = sf.read(self._source_path(name), dtype="float32")
        return self._write_audio(name, data, samplerate)

    def _export_mix(self):
        weights = self.mix_state.get("weights", {})
        muted = set(self.mix_state.get("muted", []))
        solo = set(self.mix_state.get("solo", []))
        paths = {name: self._source_path(name) for name in self.mix_stem_names}
        infos = [sf.info(path) for path in paths.values()]
        if len({info.samplerate for info in infos}) != 1:
            raise RuntimeError("请检查分轨文件和采样率")
        samplerate = infos[0].samplerate
        mix = np.zeros((max(info.frames for info in infos), 2), dtype=np.float32)
        for name, path in paths.items():
            if name in muted or (solo and name not in solo):
                continue
            weight = float(weights.get(name, 1.0))
            if not weight:
                continue
            offset = 0
            for samples in sf.blocks(path, blocksize=65536, dtype="float32", always_2d=True):
                mix[offset:offset + len(samples)] += samples[:, :2] * weight
                offset += len(samples)
        np.clip(mix, -1.0, 1.0, out=mix)
        return self._write_audio("mixdown", mix, samplerate)

    def export_mixdown(self):
        """Export the configured mixdown through the worker's public API."""
        return self._export_mix()

