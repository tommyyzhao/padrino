"""Procedural sound effects for mafia2video: 48 kHz stereo float32, deterministic per name+seed.

One-shots are keyed by ``Mark.kind`` (see ``ONE_SHOTS``); beds are loopable (``BEDS``). Everything
is layered noise + decaying partials, shaped with FFT filters and a synthetic-IR room reverb.
Every render is peak-normalised to 0.8, so the mixer owns all levels.
"""

from __future__ import annotations

import zlib
from collections.abc import Callable

import numpy as np
import numpy.typing as npt

SR = 48_000
Samples = npt.NDArray[np.float32]
F = npt.NDArray[np.float64]

# ---------------------------------------------------------------------------
# DSP bits
# ---------------------------------------------------------------------------


def _t(n: int) -> F:
    return np.arange(n) / SR


def _env(n: int, attack: float, decay: float) -> F:
    """Linear attack then exponential decay (``decay`` is the time to -60 dB)."""
    t = _t(n)
    a = np.minimum(1.0, t / max(attack, 1e-4))
    return np.asarray(a * 10 ** (-3 * t / max(decay, 1e-3)))


def _filt(x: F, lo: float | None = None, hi: float | None = None, order: int = 4) -> F:
    """Zero-phase Butterworth-shaped band filter in the frequency domain (circular)."""
    n = len(x)
    f = np.fft.rfftfreq(n, 1 / SR)
    g = np.ones_like(f)
    if lo:
        g *= 1 / np.sqrt(1 + (lo / np.maximum(f, 1e-9)) ** (2 * order))
    if hi:
        g *= 1 / np.sqrt(1 + (np.maximum(f, 1e-9) / hi) ** (2 * order))
    return np.asarray(np.fft.irfft(np.fft.rfft(x) * g, n=n))


def _noise(rng: np.random.Generator, n: int) -> F:
    return rng.standard_normal(n)


def _place(dst: F, src: F, at: float) -> None:
    i = int(at * SR)
    if i >= len(dst):
        return
    seg = src[: len(dst) - i]
    dst[i : i + len(seg)] += seg


def _reverb(x: F, rng: np.random.Generator, t60: float, wet: float, damp: float = 5000.0) -> F:
    """Stereo reverb: convolve with decaying, damped, decorrelated noise IRs. Returns (n+tail, 2)."""
    n_ir = int(SR * t60)
    t = _t(n_ir)
    out = []
    size = 1 << (len(x) + n_ir).bit_length()
    fx = np.fft.rfft(x, size)
    for _ in range(2):
        ir = _filt(_noise(rng, n_ir), 120, damp, 2) * 10 ** (-3 * t / t60)
        ir[: int(0.004 * SR)] *= np.linspace(0, 1, int(0.004 * SR))  # soften the first ms
        ir /= np.sqrt((ir**2).sum()) + 1e-12
        out.append(np.fft.irfft(fx * np.fft.rfft(ir, size), size)[: len(x) + n_ir])
    wet_sig = np.stack(out, axis=1)
    dry = np.zeros_like(wet_sig)
    dry[: len(x)] = x[:, None]
    return np.asarray(dry * (1 - wet) + wet_sig * wet * 1.6)


def _stereo(x: F, rng: np.random.Generator, width: float = 0.15) -> F:
    """Mono -> stereo with a tiny Haas offset so it does not sit dead centre."""
    d = int(rng.uniform(0.0003, 0.0008) * SR)
    left, right = x, np.concatenate([np.zeros(d), x[: len(x) - d]])
    pan = rng.uniform(-width, width)
    return np.stack([left * (1 - pan), right * (1 + pan)], axis=1)


def _finish(x: F, peak: float = 0.8, fade: float = 0.01) -> Samples:
    x = x.copy()
    k = min(int(fade * SR), len(x) // 2)
    if k:
        ramp = np.linspace(1, 0, k)
        x[-k:] *= ramp[:, None] if x.ndim == 2 else ramp
    m = float(np.abs(x).max())
    return np.asarray(x * (peak / m if m > 0 else 1.0), dtype=np.float32)


def _pad(x: F, seconds: float) -> F:
    n = int(seconds * SR)
    return x[:n] if len(x) >= n else np.concatenate([x, np.zeros(n - len(x))])


def _bell(t: F, f0: float, decay: float, partials: tuple[float, ...], amps: tuple[float, ...]) -> F:
    out = np.zeros_like(t)
    for p, a in zip(partials, amps, strict=True):
        out += a * np.sin(2 * np.pi * f0 * p * t) * 10 ** (-3 * t * p**0.6 / decay)
    return out


reverb = _reverb
filt = _filt

# ---------------------------------------------------------------------------
# One-shots (mono build -> reverb/stereo -> normalise)
# ---------------------------------------------------------------------------


def vote(rng: np.random.Generator) -> Samples:
    """Soft pen / ballot tap on paper."""
    n = int(0.12 * SR)
    t = _t(n)
    tap = _filt(_noise(rng, n), 2500, 9000, 2) * _env(n, 0.0002, 0.008)
    body = np.sin(2 * np.pi * 260 * t) * _env(n, 0.0005, 0.02) * 0.4
    x = _pad(tap * 0.7 + body, 0.15)
    return _finish(_reverb(x, rng, 0.35, 0.18))


def tally(rng: np.random.Generator) -> Samples:
    """Muffled drum thud."""
    n = int(0.7 * SR)
    t = _t(n)
    f = 55 + 90 * np.exp(-t * 45)
    body = np.sin(2 * np.pi * np.cumsum(f) / SR) * _env(n, 0.002, 0.22)
    skin = _filt(_noise(rng, n), 80, 900, 3) * _env(n, 0.0005, 0.035)
    x = _filt(body + skin * 0.9, None, 700, 2)
    return _finish(_reverb(x, rng, 0.6, 0.2, 1500))


def protect(rng: np.random.Generator) -> Samples:
    """Soft shimmering swell."""
    n = int(3.2 * SR)
    t = _t(n)
    x = np.zeros(n)
    for i, f in enumerate((392.0, 587.3, 784.0, 1174.7, 1568.0)):
        vib = 1 + 0.003 * np.sin(2 * np.pi * (4.5 + i * 0.7) * t + rng.uniform(0, 6.28))
        x += np.sin(2 * np.pi * f * t * vib + rng.uniform(0, 6.28)) / (1 + i * 0.6)
    swell = np.sin(np.pi * np.clip(t / 3.0, 0, 1) ** 1.6) ** 2 * (1 - np.exp(-t * 3))
    air = _filt(_noise(rng, n), 3000, 9000, 2) * 0.15
    x = (x * 0.4 + air) * swell
    return _finish(_reverb(x, rng, 1.8, 0.45, 7000), 0.7, 0.05)


def investigate(rng: np.random.Generator) -> Samples:
    """Camera shutter: two mechanical clicks."""
    out = np.zeros(int(0.5 * SR))
    for at, amp in ((0.0, 1.0), (0.075, 0.75)):
        n = int(0.06 * SR)
        t = _t(n)
        click = _filt(_noise(rng, n), 1500, 9000, 2) * _env(n, 0.0002, 0.007)
        ring = np.sin(2 * np.pi * 2300 * t) * _env(n, 0.0003, 0.008) * 0.12
        thunk = np.sin(2 * np.pi * 320 * t) * _env(n, 0.001, 0.035) * 0.6
        _place(out, (click + ring + thunk) * amp, at)
    return _finish(_reverb(out, rng, 0.4, 0.12))


def kill(rng: np.random.Generator) -> Samples:
    """Distant muffled gunshot with a long reverb tail."""
    n = int(0.6 * SR)
    t = _t(n)
    crack = _filt(_noise(rng, n), 300, 4000, 2) * _env(n, 0.0002, 0.05)
    boom = np.sin(2 * np.pi * np.cumsum(38 + 90 * np.exp(-t * 30)) / SR) * _env(n, 0.001, 0.4)
    x = _filt(crack * 0.9 + boom * 1.2, 30, 2200, 3)
    return _finish(_reverb(x, rng, 3.2, 0.7, 2500), 0.85, 0.2)


def save(rng: np.random.Generator) -> Samples:
    """Reverse swell into a ringing chime."""
    n_sw = int(1.1 * SR)
    t = _t(n_sw)
    sw = _filt(_noise(rng, n_sw), 800, 8000, 2) * 0.5 + np.sin(2 * np.pi * 880 * t) * 0.3
    sw = (sw * _env(n_sw, 0.0005, 0.5))[::-1] * np.linspace(0.2, 1, n_sw) ** 1.5
    n_ch = int(3.5 * SR)
    tc = _t(n_ch)
    chime = _bell(tc, 880.0, 2.6, (1.0, 2.76, 5.40, 8.93), (1.0, 0.5, 0.25, 0.12))
    chime *= np.minimum(1.0, tc / 0.002)
    x = np.concatenate([sw * 0.8, chime])
    return _finish(_reverb(x, rng, 2.0, 0.35, 8000), 0.8, 0.1)


def death(rng: np.random.Generator) -> Samples:
    """Low piano-cluster thud plus a hiss."""
    n = int(3.2 * SR)
    t = _t(n)
    x = np.zeros(n)
    for f in (55.0, 58.3, 65.4, 69.3, 82.4):  # A1 Bb1 C2 Db2 E2: a murky cluster
        for h in range(1, 7):
            x += (
                np.sin(2 * np.pi * f * h * t * (1 + 0.0001 * h * h)) / h**1.6 * 10 ** (-3 * t / 2.4)
            )
    hammer = _filt(_noise(rng, n), 60, 700, 3) * _env(n, 0.0005, 0.06) * 1.5
    hiss = _filt(_noise(rng, n), 4000, 12000, 2) * _env(n, 0.3, 1.2) * 0.02
    x = _filt(x * 0.5 + hammer * 0.9, 35, 4000, 2) + hiss
    return _finish(_reverb(x, rng, 2.4, 0.4, 3500), 0.85, 0.15)


def _key(rng: np.random.Generator, bright: float) -> F:
    n = int(0.05 * SR)
    t = _t(n)
    clack = _filt(_noise(rng, n), 1500, 6000, 2) * _env(n, 0.0002, 0.015)
    return np.asarray(clack + np.sin(2 * np.pi * 240 * t) * _env(n, 0.0005, 0.02) * bright)


def finding(rng: np.random.Generator) -> Samples:
    """Typewriter keys, then a carriage bell."""
    out = np.zeros(int(3.4 * SR))
    at = 0.0
    for _ in range(9):
        _place(out, _key(rng, rng.uniform(0.5, 1.0)) * rng.uniform(0.6, 1.0), at)
        at += rng.uniform(0.06, 0.13)
    tb = _t(int(2.0 * SR))
    ding = _bell(tb, 2350.0, 1.6, (1.0, 2.3, 3.7), (1.0, 0.35, 0.15)) * np.minimum(1, tb / 0.001)
    _place(out, ding * 0.7, at + 0.12)
    return _finish(_reverb(out, rng, 0.7, 0.18))


def stamp(rng: np.random.Generator) -> Samples:
    """Rubber stamp thump."""
    n = int(0.5 * SR)
    t = _t(n)
    thump = np.sin(2 * np.pi * np.cumsum(70 + 80 * np.exp(-t * 50)) / SR) * _env(n, 0.001, 0.18)
    pad = _filt(_noise(rng, n), 200, 1800, 2) * _env(n, 0.0005, 0.05)
    x = _filt(thump * 1.1 + pad * 0.35, 40, 1400, 3)  # no top end: the stamp read as harsh
    return _finish(_reverb(x, rng, 0.5, 0.15, 3000))


def flip(rng: np.random.Generator) -> Samples:
    """Card flip / paper whoosh."""
    n = int(0.45 * SR)
    t = _t(n)
    sweep = np.zeros(n)
    base = _noise(rng, n)
    for lo, hi, gain in ((600, 1500, 1.0), (1500, 3500, 0.8), (3500, 8000, 0.5)):
        sweep += (
            _filt(base, lo, hi, 2)
            * gain
            * np.exp(-0.5 * ((t - lo / 9000 * 0.35 - 0.05) / 0.08) ** 2)
        )
    snap = _filt(_noise(rng, n), 2000, 9000, 2) * _env(n, 0.0003, 0.012) * 0.8
    x = sweep + np.concatenate([np.zeros(int(0.22 * SR)), snap[: n - int(0.22 * SR)]])
    return _finish(_reverb(x, rng, 0.3, 0.12))


def verdict(rng: np.random.Generator) -> Samples:
    """Gavel: two wooden knocks."""
    out = np.zeros(int(1.5 * SR))
    for at, amp in ((0.0, 1.0), (0.32, 0.85)):
        n = int(0.3 * SR)
        t = _t(n)
        wood = (np.sin(2 * np.pi * 420 * t) + 0.6 * np.sin(2 * np.pi * 870 * t + 1)) * _env(
            n, 0.0004, 0.09
        )
        knock = _filt(_noise(rng, n), 300, 4500, 2) * _env(n, 0.0002, 0.03)
        low = np.sin(2 * np.pi * 110 * t) * _env(n, 0.001, 0.12)
        _place(out, (wood * 0.5 + knock + low * 0.7) * amp, at)
    return _finish(_reverb(out, rng, 1.2, 0.3, 5000))


def title(rng: np.random.Generator) -> Samples:
    """Distant thunder: crack, then rolling rumble."""
    n = int(6.0 * SR)
    rumble = _filt(_noise(rng, n), 25, 220, 3)
    wob = _filt(_noise(rng, n), None, 3, 2)
    wob = 0.5 + 0.5 * wob / (np.abs(wob).max() + 1e-9)
    body = rumble * (0.3 + wob) * _env(n, 0.03, 4.5)
    crack = _filt(_noise(rng, n), 500, 6000, 2) * _env(n, 0.0005, 0.35) * 0.9
    roll = _filt(_noise(rng, n), 40, 400, 2) * _env(n, 0.05, 4.0) * wob * 0.6
    return _finish(_reverb(body + crack + roll, rng, 2.5, 0.35, 1800), 0.85, 0.4)


def cast_in(rng: np.random.Generator) -> Samples:
    """Camera-flash pop with a fading capacitor whine."""
    n = int(1.0 * SR)
    t = _t(n)
    pop = _filt(_noise(rng, n), 800, 9000, 2) * _env(n, 0.0002, 0.03)
    thump = np.sin(2 * np.pi * np.cumsum(160 * np.exp(-t * 40) + 60) / SR) * _env(n, 0.0005, 0.06)
    whine = (
        np.sin(2 * np.pi * np.cumsum(7500 - 3500 * (1 - np.exp(-t * 4))) / SR)
        * _env(n, 0.002, 0.15)
        * 0.01
    )
    return _finish(_reverb(pop * 0.8 + thump * 0.6 + whine, rng, 0.5, 0.15))


ONE_SHOTS: dict[str, Callable[[np.random.Generator], Samples]] = {
    "vote": vote, "tally": tally, "protect": protect, "investigate": investigate,
    "kill": kill, "save": save, "death": death, "finding": finding, "stamp": stamp,
    "flip": flip, "verdict": verdict, "title": title, "cast_in": cast_in,
}  # fmt: skip

# ---------------------------------------------------------------------------
# Beds (seamless loops: circular FFT filters, events wrap around)
# ---------------------------------------------------------------------------


def _wrap_place(dst: F, src: F, at: int) -> None:
    idx = (at + np.arange(len(src))) % len(dst)
    np.add.at(dst, idx, src)


def rain(rng: np.random.Generator, seconds: float = 20.0) -> Samples:
    n = int(seconds * SR)
    chans = []
    for _ in range(2):
        hiss = (
            _filt(_noise(rng, n), 1500, 7000, 2) * 0.22 + _filt(_noise(rng, n), 100, 500, 2) * 0.2
        )
        drops = np.zeros(n)
        for _ in range(int(seconds * 420)):
            m = int(0.012 * SR)
            d = _filt(_noise(rng, m), 2500, 10000, 2) * _env(m, 0.0003, 0.006)
            _wrap_place(drops, d * rng.uniform(0.1, 1.0) ** 1.5 * 1.2, int(rng.integers(0, n)))
        swell = 1 + 0.15 * np.sin(2 * np.pi * _t(n) / seconds * 3 + rng.uniform(0, 6.28))
        chans.append((hiss + drops) * swell)
    return _finish(np.stack(chans, axis=1), 0.5, 0.0)


def room_tone(rng: np.random.Generator, seconds: float = 8.0) -> Samples:
    n = int(seconds * SR)
    hum = _filt(_noise(rng, n), 30, 160, 3) * 1.0 + _filt(_noise(rng, n), 300, 2500, 2) * 0.05
    ticks = np.zeros(n)
    for i in range(int(seconds)):  # 1 Hz tick-tock
        m = int(0.05 * SR)
        t = _t(m)
        f = 1900.0 if i % 2 == 0 else 1500.0
        tk = (_filt(_noise(rng, m), 1000, 5000, 2) + np.sin(2 * np.pi * f * t)) * _env(
            m, 0.0002, 0.012
        )
        _wrap_place(ticks, tk * (0.25 if i % 2 == 0 else 0.2), int(i * SR))
    ticks_st = _stereo(_filt(ticks, 600, 7000, 2), rng, 0.3)
    return _finish(_stereo(hum, rng, 0.0) * 0.8 + ticks_st * 0.5, 0.5, 0.0)


def crackle(rng: np.random.Generator, seconds: float = 12.0) -> Samples:
    n = int(seconds * SR)
    chans = []
    for _ in range(2):
        pops = np.zeros(n)
        for _ in range(int(seconds * 14)):
            m = int(rng.uniform(0.001, 0.006) * SR)
            p = _filt(_noise(rng, m), 800, 12000, 2) * _env(m, 0.0001, m / SR * 0.6)
            _wrap_place(pops, p * rng.uniform(0.05, 1.0) ** 3, int(rng.integers(0, n)))
        hiss = _filt(_noise(rng, n), 2500, 14000, 1) * 0.008
        chans.append(pops + hiss)
    return _finish(np.stack(chans, axis=1), 0.5, 0.0)


BEDS: dict[str, Callable[..., Samples]] = {"rain": rain, "room": room_tone, "crackle": crackle}


def render(name: str, seed: int = 0) -> Samples:
    """Render a one-shot or bed by name; identical every time for the same (name, seed)."""
    rng = np.random.default_rng(zlib.crc32(name.encode()) + seed)
    fn = ONE_SHOTS.get(name) or BEDS.get(name)
    if fn is None:
        raise KeyError(f"unknown sfx {name!r}")
    out = fn(rng)
    return out if out.ndim == 2 else np.stack([out, out], axis=1)
