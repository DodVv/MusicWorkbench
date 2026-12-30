"""Opt-in checks for a mostly single-note electric lead.

The ONNX detector remains responsible for proposing the notes. Independent
period estimates can support an octave correction or reject a doubled
harmonic. Never add an attack, modify a source timestamp or force a chord
to one voice. Store evidence so the player can audit the decisions.
"""
from math import ceil, floor, log2
from statistics import median

import numpy as np
from scipy.fft import irfft, next_fast_len, rfft


def _period(signal, rate, low, high):
    """First strong peak of energy-normalized autocorrelation in the guitar range."""
    x = np.asarray(signal, dtype=np.float64)
    size = len(x)
    x = x - x.mean()
    energy = np.empty(size + 1)
    energy[0] = 0
    np.cumsum(x*x, out=energy[1:])
    if energy[-1] < size * 1e-8:
        return None

    def samples(midi):
        return rate / (440 * 2 ** ((midi - 69) / 12))

    left = max(2, floor(samples(high + .6)))
    right = min(size // 3, ceil(samples(low - .6)))
    if left >= right:
        return None
    fft_size = next_fast_len(size + right + 2, real=True)
    spectrum = rfft(x, fft_size)
    corr = irfft(spectrum * spectrum.conj(), fft_size)[:right+2]
    lags = np.arange(len(corr))
    score = 2*corr / np.maximum(energy[size-lags] + energy[-1]-energy[lags], 1e-14)
    middle = score[left:right+1]
    peaks = np.flatnonzero((middle >= score[left-1:right]) & (middle > score[left+1:right+2])) + left
    if not peaks.size:
        return None
    good = peaks[score[peaks] >= max(.76, float(score[peaks].max())-.055)]
    if not good.size:
        return None
    lag = int(good[0])
    a, b, c = score[lag-1:lag+2]
    correction = max(-.5, min(.5, .5 * (c-a) / max(2*b-a-c, 1e-12)))
    pitch = 69 + 12*log2(rate/(lag+correction)/440)
    half = round((lag+correction)/2)
    contrast = b-max(score[max(1,half-1):half+2])
    return pitch, float(b), float(contrast)


def _evidence(audio, start, end, rate, low, high):
    """Ask for three agreeing windows away from the initial pick and next attack."""
    first = max(0, round((start + .007)*rate))
    last = min(len(audio), round((min(end, start+.16)-.005)*rate))
    width = min(round(.066*rate), int((last-first)*.62))
    if width < .032*rate:
        return None
    readings = []
    for pos in (first, (first+last-width)//2, last-width):
        reading = _period(audio[pos:pos+width], rate, low, high)
        if reading is None:
            return None
        readings.append(reading)
    pitches, clarity, contrast = zip(*readings)
    center = median(pitches)
    if (max(pitches)-min(pitches) > .38 or abs(center-round(center)) > .36
            or median(clarity) < .84 or not low <= round(center) <= high):
        return None
    return round(center), round(center, 2), min(contrast)


def refine_harmonics(notes, audio, frames, low, progress):
    from .transcribe import RATE, DT, _attacks

    groups = _attacks(notes)
    counts = dict(groups=len(groups), checked=0, octaves=0, partials=0, fastAttacks=0)
    rejected = set()
    octave_candidates = []
    high = low + frames.shape[1] - 1
    for i, group in enumerate(groups):
        if i % 32 == 0:
            progress(.85 + .05*i/len(groups), "正在核对单音基频与泛音")
        if len(group) > 3:
            continue
        when = group[0]["time"]
        stop = max(n["end"] for n in group)
        if i+1 < len(groups):
            stop = min(stop, groups[i+1][0]["time"])
        probe = _evidence(audio, when, stop, RATE, low, high)
        if probe is None:
            continue
        pitch, measured, contrast = probe
        counts["checked"] += 1
        anchor = next((n for n in group if n["midi"] == pitch), None)
        if anchor:
            for n in group:
                if (n["midi"]-pitch in (12, 19, 24) and contrast >= .10 and
                        abs(n["time"]-anchor["time"]) <= .033 and
                        n["end"] <= anchor["end"] + .07 and
                        n["confidence"] < anchor["confidence"] + .10):
                    rejected.add(id(n))
                    anchor.setdefault("soloPartials", []).append(n["midi"])
                    counts["partials"] += 1
            continue
        if len(group) != 1 or abs(group[0]["midi"]-pitch) != 12:
            continue
        note = group[0]
        # A missing fundamental, a deliberate octave jump and a bleed from
        # another part are all plausible. Require extra support before lowering it.
        left = max(0, round(when/DT))
        right = min(len(frames), left+10, max(left+1, round(stop/DT)))
        support = np.count_nonzero(frames[left:right, pitch-low] >= .22) >= 3
        note["soloMeasured"] = measured
        if note["midi"]-pitch == 12 and contrast >= .16 and support:
            octave_candidates.append((i, note, pitch))

    # Evaluate the two neighbours after removing corroborated partials on
    # BOTH sides. Snapshot the pitches so one correction cannot cause another.
    context = [[(n["time"], n["midi"]) for n in group if id(n) not in rejected] for group in groups]
    for i, note, pitch in octave_candidates:
        if 0 < i < len(context)-1 and all(
                len(neighbor)==1 and .05 <= abs(neighbor[0][0]-note["time"]) <= .26
                and abs(neighbor[0][1]-pitch) <= 4
                for neighbor in (context[i-1], context[i+1])):
            note["soloOriginal"] = note["midi"]
            note["midi"] = pitch
            counts["octaves"] += 1
    return [n for n in notes if id(n) not in rejected], counts


def _place(times, lower, upper):
    """Keep successive plucks distinct with at most 45 ticks of displacement."""
    prior = {lower: 0.}
    history = []
    for when in times:
        low = max(0, ceil((when-45)/60))
        high = floor((when+45)/60)
        stage = {}
        for position in range(low, high+1):
            tick = position*60
            if tick >= upper:
                continue
            choices = [(cost, prev) for prev, cost in prior.items() if prev < tick]
            if choices:
                cost, prev = min(choices)
                stage[tick] = (cost+(tick-when)**2, prev)
        if not stage:
            return None
        history.append(stage)
        prior = {tick: pair[0] for tick, pair in stage.items()}
    tick = min(prior, key=prior.get)
    result = []
    for stage in reversed(history):
        result.append(tick)
        tick = stage[tick][1]
    return result[::-1]


def unstack_attacks(notes, bpm, offset):
    """Resolve collisions only within fast runs of individually detected attacks."""
    from .transcribe import _attacks
    groups = _attacks(notes)
    speed = bpm*8
    changed = 0
    start = 0
    while start < len(groups):
        if len(groups[start]) != 1:
            start += 1
            continue
        stop = start+1
        while stop < len(groups) and len(groups[stop]) == 1:
            if (groups[stop][0]["time"]-groups[stop-1][0]["time"])*speed > 150:
                break
            stop += 1
        run = [g[0] for g in groups[start:stop]]
        collision = any(a["tick"] == b["tick"] for a,b in zip(run, run[1:]))
        if collision:
            lower = groups[start-1][0]["tick"] if start else -60
            upper = groups[stop][0]["tick"] if stop < len(groups) else float('inf')
            placed = _place([(n["time"]-offset)*speed for n in run],lower,upper)
            if placed:
                for i,(n,tick) in enumerate(zip(run,placed)):
                    if tick != n["tick"]:
                        changed += 1
                        n["soloRetimed"] = True
                    n["tick"] = tick
                    n["soloGrid"] = 60
                    end = round((n["end"]-offset)*speed/60)*60
                    if i+1 < len(run):
                        end = min(end,placed[i+1])
                    n["ticks"] = max(60,end-tick)
            else:
                for a,b in zip(run,run[1:]):
                    if a["tick"]==b["tick"]:
                        a["soloCollision"]=b["soloCollision"]=True
        start = stop
    return changed


def pitch_trace(path, start, end):
    """A bounded, on-demand view of the selected PCM; no score-dependent pitch prior."""
    import subprocess
    from .transcribe import RATE

    if not 0 <= start < end <= 1201 or end-start < .03:
        raise ValueError("音符太短或超过录音范围，请重新选择")
    duration = min(6., end-start)
    args = ["ffmpeg", "-nostdin", "-v", "error", "-protocol_whitelist", "file",
            "-ss", f"{start:.6f}", "-i", str(path), "-map", "0:a:0", "-vn",
            "-t", f"{duration:.6f}", "-ac", "1", "-ar", str(RATE), "-f", "f32le", "pipe:1"]
    try:
        pcm = subprocess.run(args, check=True, capture_output=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError("无法读取这段吉他轨，请检查本机音频文件") from exc
    samples = np.frombuffer(pcm,dtype="<f4")
    if len(samples) < RATE*.03 or not np.isfinite(samples).all():
        raise ValueError("这段录音过短或不可读，无法分析音高")
    # An analysis window stays inside the selected note. Its timestamp is
    # the window centre, so we draw nothing at unsupported endpoints.
    duration = len(samples)/RATE
    size = min(round(.054*RATE), round(len(samples)*.78))
    if size < .024*RATE:
        raise ValueError("所选音符太短，请直接复听")
    count = max(2, min(301, int((len(samples)-size)/(.009*RATE))+1))
    offsets = np.linspace(0,len(samples)-size,count,dtype=int)
    points = []
    for offset in offsets:
        result = _period(samples[offset:offset+size],RATE,35,93)
        value = round(result[0],3) if result and result[1] >= .82 else None
        points.append([round((float(offset)+size/2)/RATE,5), value])
    return dict(duration=round(duration,5), points=points)
