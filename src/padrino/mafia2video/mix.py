"""Final mix for mafia2video: voices + score + SFX + beds -> one -14 LUFS wav.

Everything is built at 48 kHz stereo float32 in numpy, then mastered with a two-pass ffmpeg
``loudnorm`` (-14 LUFS integrated, -1 dBTP) to 24-bit PCM. Pure function of the timeline JSON, the
clip wavs beside it and the music library, so re-mixing is cheap and deterministic.
"""

from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path

import numpy as np
import numpy.typing as npt

from padrino.mafia2video import score, sfx
from padrino.mafia2video.schema import Clip, TimedBeat, Timeline
from padrino.mafia2video.tts import moving_average, read_wav, resample, write_wav

SR = 48_000
Samples = npt.NDArray[np.float32]
F = npt.NDArray[np.float64]

TARGET_LUFS = -14.0
TRUE_PEAK = -1.0
TAIL_S = 2.5

# One-shot levels (linear, relative to a peak-0.8 render). Voices sit around -23 dBFS RMS.
SFX_GAIN = {
    "vote": 0.22, "tally": 0.30, "protect": 0.22, "investigate": 0.26, "kill": 0.40,
    "save": 0.28, "death": 0.38, "finding": 0.17, "stamp": 0.27, "flip": 0.20,
    "verdict": 0.36, "title": 0.30, "cast_in": 0.22,
}  # fmt: skip
SFX_ALIAS = {"nominate": "vote", "trial_vote": "vote"}
BED_GAIN = {"rain": 0.08, "room": 0.05, "crackle": 0.03}
MUSIC_RMS = 0.085
VOICE_RMS = 0.15  # speaking-frame RMS every voice channel is matched to (= the old narration level)
STING_GAIN = 0.55

# ---------------------------------------------------------------------------
# Voices
# ---------------------------------------------------------------------------


def _mono_to_stereo(x: F) -> F:
    return np.stack([x, x], axis=1)


def _echo(x: F, taps: Sequence[tuple[float, float]]) -> F:
    out = np.zeros(len(x) + int(max(d for d, _ in taps) * SR) + 1)
    out[: len(x)] += x
    for delay, gain in taps:
        i = int(delay * SR)
        out[i : i + len(x)] += sfx.filt(x, None, 3200, 2) * gain
    return out


def active_rms(y: F, win: int = SR // 100) -> float:
    """RMS over speaking frames only (within 35 dB of the loudest frame), channels averaged."""
    mono = y if y.ndim == 1 else y.mean(axis=1)
    k = len(mono) // win
    if k == 0:
        return 0.0
    fr = np.sqrt((mono[: k * win].reshape(k, win) ** 2).mean(axis=1))
    live = fr[fr > fr.max() * 10 ** (-35 / 20)]
    return float(np.sqrt((live**2).mean())) if len(live) else 0.0


def process_voice(x: F, channel: str) -> F:
    """24/48 kHz mono speech -> stereo with the channel's colour. Returns (n + tail, 2).

    Colour only: every channel is then level-matched on its speaking frames, so no seat or
    channel depends on how much its filter happened to cost.
    """
    rng = np.random.default_rng(7)
    if (
        channel == "narration"
    ):  # warm, close, vintage: low shelf up, top rolled off, a touch of tube
        y = sfx.filt(x, 70, 9500, 2) + 0.35 * sfx.filt(x, 90, 320, 2)
        out = _mono_to_stereo(np.tanh(y * 1.4) / 1.4)
    elif channel == "mafia":  # smoky backroom: 180 Hz-6 kHz, no resonance, a small dead room
        out = np.asarray(sfx.reverb(sfx.filt(x, 180, 6000, 2), rng, 0.28, 0.10, 3500))
    elif channel == "thought":  # intimate: full range, a soft short echo, a gentle air cut
        y = x - 0.4 * sfx.filt(x, 8000, None, 2)  # ~-4 dB shelf above 8 kHz
        echo = _echo(y, ((0.13, 0.22), (0.29, 0.10)))
        out = np.asarray(sfx.reverb(echo, rng, 0.5, 0.15, 6000))
    else:  # public: the room
        out = np.asarray(sfx.reverb(sfx.filt(x, 80, 12000, 2), rng, 0.45, 0.14, 6000))
    cur = active_rms(out)
    return out * (VOICE_RMS / cur) if cur > 0 else out


def render_voice(clips: Sequence[Clip], base: Path, n: int) -> Samples:
    track = np.zeros((n, 2))
    for c in clips:
        data, sr = read_wav(base / c.audio)
        mono = resample(data.mean(axis=1, keepdims=True), sr, SR)[:, 0].astype(np.float64)
        y = process_voice(mono, c.channel)
        i = round(c.t0 * SR)
        if i >= n:
            continue
        seg = y[: n - i]
        track[i : i + len(seg)] += seg
    return np.asarray(track, dtype=np.float32)


# ---------------------------------------------------------------------------
# Music
# ---------------------------------------------------------------------------


def _rms_norm(x: Samples, rms: float) -> Samples:
    cur = float(np.sqrt(np.mean(x.astype(np.float64) ** 2))) or 1.0
    return np.asarray(x * (rms / cur), dtype=np.float32)


def _xfade_curves(n: int) -> tuple[F, F]:
    p = np.linspace(0.0, np.pi / 2, n)
    return np.sin(p), np.cos(p)  # equal power


def fill_loop(cue: Samples, n: int, start: int = 0, xf: float = 3.0) -> Samples:
    """``n`` samples of ``cue`` looped with an equal-power crossfade on every repeat."""
    x = np.concatenate([cue[start:], cue[:start]]) if start else cue
    xs = min(int(xf * SR), len(x) // 4)
    out = np.zeros((n + len(x), 2), dtype=np.float64)
    fade_in, fade_out = _xfade_curves(xs)
    pos = 0
    first = True
    while pos < n:
        piece = x.astype(np.float64).copy()
        if not first:
            piece[:xs] *= fade_in[:, None]
        piece[-xs:] *= fade_out[:, None]
        out[pos : pos + len(piece)] += piece
        pos += len(piece) - xs
        first = False
    return np.asarray(out[:n], dtype=np.float32)


def _segments(beats: Sequence[TimedBeat], end: float) -> list[tuple[str, float, float]]:
    """Merge consecutive beats of the same mood. Stings do not break the bed under them."""
    segs: list[tuple[str, float, float]] = []
    for b in beats:
        mood = segs[-1][0] if b.mood == "sting" and segs else ("" if b.mood == "sting" else b.mood)
        if not mood:
            continue
        if segs and segs[-1][0] == mood:
            segs[-1] = (mood, segs[-1][1], b.t1)
        else:
            segs.append((mood, b.t0, b.t1))
    if segs:
        segs[-1] = (segs[-1][0], segs[-1][1], end)
    return segs


def render_music(
    tl: Timeline, library: dict[str, Path], n: int, xf: float = 1.75
) -> tuple[Samples, Samples]:
    """(bed, stings): crossfaded looped moods under the film, and one-shot stingers."""
    bed = np.zeros((n, 2), dtype=np.float32)
    stings = np.zeros((n, 2), dtype=np.float32)
    cues: dict[str, Samples] = {}
    cursor: dict[str, int] = {}
    segs = _segments(tl.beats, n / SR)
    if segs and tl.beats and tl.beats[0].mood == "sting":
        segs[0] = (segs[0][0], 0.0, segs[0][2])
    half = int(xf * SR / 2)
    for k, (mood, t0, t1) in enumerate(segs):
        if mood not in cues:
            cues[mood] = _rms_norm(score.load_cue(mood, library), MUSIC_RMS)
        cue = cues[mood]
        a = max(0, int(t0 * SR) - (half if k else 0))
        z = min(n, int(t1 * SR) + half)
        if z <= a:
            continue
        seg = fill_loop(cue, z - a, cursor.get(mood, 0) % len(cue))
        cursor[mood] = cursor.get(mood, 0) + (z - a) - 2 * half
        fi = min(int(xf * SR) if k else int(0.6 * SR), (z - a) // 2)
        fo = min(int(xf * SR) if k < len(segs) - 1 else int(TAIL_S * SR), (z - a) // 2)
        fade = np.ones(z - a)
        fade[:fi] = _xfade_curves(fi)[0]
        if fo:
            fade[-fo:] = _xfade_curves(fo)[1]
        bed[a:z] += (seg * fade[:, None]).astype(np.float32)
    if "sting" in library:
        st = _rms_norm(score.load_cue("sting", library), 0.2) * STING_GAIN
        for b in tl.beats:
            if b.mood == "sting":
                i = int(b.t0 * SR)
                part = st[: n - i]
                stings[i : i + len(part)] += part
    return bed, stings


def duck_curve(
    voice: Samples,
    n: int,
    depth_db: float = -16.0,
    attack_ms: float = 80.0,
    release_ms: float = 600.0,
    lookahead_ms: float = 100.0,
) -> F:
    """Per-sample music gain: drops ``depth_db`` while anyone speaks (envelope follower)."""
    hop = SR // 100
    frames = n // hop + 2
    mono = np.abs(voice).max(axis=1) if len(voice) else np.zeros(0)
    pad = np.zeros(frames * hop)
    pad[: len(mono)] = mono
    rms = np.sqrt((pad.reshape(frames, hop) ** 2).mean(axis=1))
    active = (rms > 10 ** (-50 / 20)).astype(np.float64)
    active = np.roll(active, -round(lookahead_ms / 10))
    floor = 10 ** (depth_db / 20)
    a_att, a_rel = np.exp(-10 / attack_ms), np.exp(-10 / release_ms)
    g = np.empty(frames)
    cur = 1.0
    for i, act in enumerate(active):
        tgt = floor if act else 1.0
        coef = a_att if tgt < cur else a_rel
        cur = tgt + (cur - tgt) * coef
        g[i] = cur
    return np.interp(np.arange(n) / hop, np.arange(frames), g)


# ---------------------------------------------------------------------------
# SFX + beds
# ---------------------------------------------------------------------------


def render_sfx(tl: Timeline, n: int) -> Samples:
    out = np.zeros((n, 2), dtype=np.float32)
    cache: dict[str, Samples] = {}
    for b in tl.beats:
        for m in b.marks:
            kind = SFX_ALIAS.get(m.kind, m.kind)  # nominations and trial ballots sound like ballots
            if kind not in SFX_GAIN:
                continue
            if kind not in cache:
                cache[kind] = sfx.render(kind)
            i = int(m.t * SR)
            if i >= n:
                continue
            part = cache[kind][: n - i] * SFX_GAIN[kind]
            out[i : i + len(part)] += part
    return out


def _wants_rain(b: TimedBeat) -> bool:
    k = b.beat.kind
    scene = getattr(b.beat, "scene", "")
    return k == "title" or b.state.is_night or (k == "narration" and scene in ("city", "night"))


def _wants_room(b: TimedBeat) -> bool:
    return not b.state.is_night and not _wants_rain(b) and b.beat.kind not in ("outro", "verdict")


def _bed_gain(tl: Timeline, n: int, want: Callable[[TimedBeat], bool], fade: float = 1.2) -> F:
    g = np.zeros(n)
    for b in tl.beats:
        if want(b):
            g[int(b.t0 * SR) : int(b.t1 * SR)] = 1.0
    k = int(fade * SR)
    if k and g.any():  # smooth the on/off edges
        for _ in range(2):  # two box passes ~ a triangular fade
            g = moving_average(g, k)
    return g


def render_beds(tl: Timeline, n: int) -> Samples:
    out = np.zeros((n, 2))
    beds: tuple[tuple[str, Callable[[TimedBeat], bool] | None], ...] = (
        ("rain", _wants_rain),
        ("room", _wants_room),
        ("crackle", None),
    )
    for name, want in beds:
        loop = sfx.render(name)
        bed = np.tile(loop, (n // len(loop) + 1, 1))[:n].astype(np.float64)
        gain = np.ones(n) if want is None else _bed_gain(tl, n, want)
        out += bed * (gain * BED_GAIN[name])[:, None]
    return np.asarray(out, dtype=np.float32)


# ---------------------------------------------------------------------------
# Master
# ---------------------------------------------------------------------------


def master(
    src: Path, dst: Path, lufs: float = TARGET_LUFS, tp: float = TRUE_PEAK
) -> dict[str, float]:
    """Two-pass loudnorm to 24-bit 48 kHz stereo; returns the pass-1 measurements."""
    base = f"loudnorm=I={lufs}:TP={tp}:LRA=11"
    p1 = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-i", str(src), "-af", f"{base}:print_format=json",
         "-f", "null", "-"],
        capture_output=True, text=True, check=True,
    )  # fmt: skip
    blob = p1.stderr[p1.stderr.rindex("{") : p1.stderr.rindex("}") + 1]
    m = json.loads(blob)
    af = (
        f"{base}:measured_I={m['input_i']}:measured_TP={m['input_tp']}"
        f":measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}"
        f":offset={m['target_offset']}:linear=true"
    )
    dst.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-af", af, "-ar", "48000", "-ac", "2",
         "-c:a", "pcm_s24le", str(dst)],
        check=True,
    )  # fmt: skip
    return {k: float(v) for k, v in m.items() if k.startswith("input_")}


def mix(
    timeline_path: Path,
    out_wav: Path,
    *,
    music_dir: Path | None = None,
    stems: bool = False,
    duck_db: float = -16.0,
    library: dict[str, Path] | None = None,
) -> Path:
    """Mix a timeline into ``out_wav`` (-14 LUFS, -1 dBTP, 48 kHz stereo 24-bit)."""
    tl = Timeline.model_validate_json(timeline_path.read_text())
    last = max([tl.duration, *[c.t1 for c in tl.clips]])
    n = int((last + TAIL_S) * SR)
    lib = library or score.ensure_library(music_dir, generate=False)

    voice = render_voice(tl.clips, timeline_path.parent, n)
    bed, stings = render_music(tl, lib, n)
    music = bed * duck_curve(voice, n, duck_db)[:, None].astype(np.float32) + stings
    fx = render_sfx(tl, n)
    beds = render_beds(tl, n)
    full = voice + music + fx + beds

    out_wav.parent.mkdir(parents=True, exist_ok=True)
    if stems:
        for name, arr in (("voice", voice), ("music", music), ("sfx", fx + beds)):
            write_wav(out_wav.parent / f"{name}.wav", arr, SR, 24)
    pre = out_wav.with_name(
        f"{out_wav.stem}.{os.getpid()}.pre.wav"
    )  # unique: parallel mixes must not collide
    write_wav(pre, np.clip(full, -4.0, 4.0) * 0.5, SR, 24)  # headroom; loudnorm restores level
    try:
        stats = master(pre, out_wav.with_name(f".{out_wav.name}.{os.getpid()}.tmp.wav"))
    finally:
        pre.unlink(missing_ok=True)
    out_wav.with_name(f".{out_wav.name}.{os.getpid()}.tmp.wav").replace(out_wav)  # atomic publish
    (out_wav.parent / f"{out_wav.stem}.mix.json").write_text(
        json.dumps({"premaster": stats, "target_lufs": TARGET_LUFS, "tp": TRUE_PEAK}, indent=1)
    )
    return out_wav
