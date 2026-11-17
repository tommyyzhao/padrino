"""Film score for mafia2video: a persistent per-mood music library generated with Lyria RealTime.

Each ``Mood`` has a ``Cue`` (weighted prompts + Lyria config). A cue renders once to
``<library>/<mood>-<hash>.wav`` (48 kHz stereo, cut on a bar line, short fades) and is listed in
``library.json``; the hash covers the prompts and config, so editing a cue regenerates only that
mood. If Lyria is unreachable a tiny numpy drone stands in so the film still gets a bed.

The Lyria websocket URL carries the key as ``?key=`` (the only way the endpoint accepts it), so it
is never logged and is scrubbed from error text.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, get_args

import numpy as np
import numpy.typing as npt

from padrino.mafia2video.schema import Mood
from padrino.mafia2video.tts import (
    KEY_REF,
    TTSError,
    load_keys,
    moving_average,
    pcm_s16_to_samples,
    read_wav,
    write_wav,
)

Samples = npt.NDArray[np.float32]

SR = 48_000
MOODS: tuple[str, ...] = get_args(Mood)
DEFAULT_LIBRARY = Path("~/.cache/padrino/mafia2video/music")
LYRIA_URL = (
    "wss://generativelanguage.googleapis.com/ws/"
    "google.ai.generativelanguage.v1alpha.GenerativeService.BidiGenerateMusic?key={key}"
)
LYRIA_MODEL = "models/lyria-realtime-exp"
CUE_SECONDS = 75.0
STING_SECONDS = (4.0, 6.0)


class ScoreError(RuntimeError):
    """Music generation failed; message never contains key material."""


@dataclass(frozen=True)
class Cue:
    mood: str
    prompts: tuple[tuple[str, float], ...]
    config: dict[str, Any] = field(default_factory=dict)
    seconds: float = CUE_SECONDS
    derive_from: str | None = None  # cut from another mood's take instead of generating

    @property
    def bpm(self) -> int:
        return int(self.config.get("bpm", 90))

    def digest(self) -> str:
        blob = json.dumps(
            [self.mood, self.prompts, self.config, self.seconds, self.derive_from], sort_keys=True
        )
        return hashlib.sha256(blob.encode()).hexdigest()[:12]


# Prompt text is Lyria-style: short genre / instrument / mood descriptors, weighted. Final values
# come out of the critique loop recorded in audio-lab/README.md.
NOIR = "1940s film noir score"
CUES: dict[str, Cue] = {
    "overture": Cue(
        "overture",
        (
            (NOIR, 1.2),
            ("Acoustic Symphony Orchestra", 1.4),
            ("Muted Trumpets And French Horns", 1.0),
            ("Sweeping Violins", 1.0),
            ("Miklos Rozsa", 0.8),
            ("Dramatic Main Title", 0.6),
        ),
        {
            "bpm": 84,
            "guidance": 5.0,
            "density": 0.5,
            "brightness": 0.3,
            "temperature": 0.9,
            "muteDrums": True,
            "muteBass": False,
        },
    ),
    "lineup": Cue(
        "lineup",
        (
            (NOIR, 1.2),
            ("Walking Upright Bass", 1.2),
            ("Vibraphone", 1.0),
            ("Cool Jazz", 0.8),
            ("Sly", 0.6),
        ),
        {
            "bpm": 104,
            "guidance": 4.0,
            "density": 0.4,
            "brightness": 0.5,
            "temperature": 1.0,
            "muteDrums": True,
        },
    ),
    "day": Cue(
        "day",
        (
            (NOIR, 1.2),
            ("Cool Jazz Piano Trio", 1.2),
            ("Upright Bass", 1.0),
            ("Brushed Drums", 0.5),
            ("Smoky Late Night", 0.7),
        ),
        {"bpm": 88, "guidance": 4.0, "density": 0.35, "brightness": 0.35, "temperature": 1.0},
    ),
    "backroom": Cue(
        "backroom",
        (
            (NOIR, 1.2),
            ("Low Clarinet", 1.2),
            ("Upright Bass", 1.0),
            ("Sparse", 0.9),
            ("Sinister", 0.9),
        ),
        {
            "bpm": 66,
            "guidance": 4.0,
            "density": 0.2,
            "brightness": 0.2,
            "temperature": 1.0,
            "muteDrums": True,
        },
    ),
    "night": Cue(
        "night",
        (
            (NOIR, 1.2),
            ("Dark String Orchestra", 1.3),
            ("Tremolo Strings", 1.0),
            ("Distant Muted Trumpet", 0.7),
            ("Suspense", 0.8),
        ),
        {
            "bpm": 60,
            "guidance": 4.0,
            "density": 0.25,
            "brightness": 0.2,
            "temperature": 1.0,
            "muteDrums": True,
            "muteBass": False,
        },
    ),
    "tension": Cue(
        "tension",
        (
            (NOIR, 1.0),
            ("Staccato String Ostinato", 1.3),
            ("Timpani", 1.1),
            ("Suspense", 1.0),
            ("Cinematic Thriller Orchestra", 0.8),
        ),
        {"bpm": 100, "guidance": 4.0, "density": 0.55, "brightness": 0.35, "temperature": 1.0},
    ),
    "sting": Cue("sting", (), {"bpm": 100}, derive_from="tension"),
    "doom": Cue(
        "doom",
        (
            (NOIR, 1.0),
            ("Low Brass", 1.3),
            ("Piano Clusters", 1.1),
            ("Ominous", 1.1),
            ("Funeral March", 0.6),
        ),
        {
            "bpm": 56,
            "guidance": 4.0,
            "density": 0.3,
            "brightness": 0.15,
            "temperature": 1.0,
            "muteDrums": True,
        },
    ),
    "triumph": Cue(
        "triumph",
        (
            (NOIR, 1.0),
            ("Warm Brass Section", 1.3),
            ("Major Key", 1.0),
            ("Hopeful", 0.9),
            ("Orchestral Jazz", 0.7),
        ),
        {
            "bpm": 92,
            "guidance": 4.0,
            "density": 0.5,
            "brightness": 0.55,
            "temperature": 1.0,
            "muteDrums": True,
        },
    ),
    "outro": Cue(
        "outro",
        (
            (NOIR, 1.2),
            ("Solo Tenor Saxophone", 1.4),
            ("Piano", 1.0),
            ("Melancholic", 1.0),
            ("Slow Ballad", 0.8),
        ),
        {
            "bpm": 62,
            "guidance": 4.0,
            "density": 0.2,
            "brightness": 0.3,
            "temperature": 1.0,
            "muteDrums": True,
        },
    ),
}

# ---------------------------------------------------------------------------
# Lyria RealTime client
# ---------------------------------------------------------------------------

Connect = Callable[[str], Any]  # url -> async context manager yielding a websocket-like


def _default_connect(url: str) -> Any:
    import websockets

    return websockets.connect(url, max_size=None, open_timeout=30)


async def lyria_generate(
    key: str,
    cue: Cue,
    seconds: float,
    *,
    connect: Connect = _default_connect,
    idle_timeout: float = 45.0,
) -> Samples:
    """Stream ``seconds`` of music for the cue; returns 48 kHz stereo float32."""
    need = int(seconds * SR) * 4  # bytes of s16le stereo
    buf = bytearray()
    try:
        async with connect(LYRIA_URL.format(key=key)) as ws:
            await ws.send(json.dumps({"setup": {"model": LYRIA_MODEL}}))
            started = False
            while len(buf) < need:
                raw = await asyncio.wait_for(ws.recv(), idle_timeout)
                msg = json.loads(raw if isinstance(raw, str) else raw.decode())
                if "setupComplete" in msg and not started:
                    started = True
                    await ws.send(
                        json.dumps(
                            {
                                "clientContent": {
                                    "weightedPrompts": [
                                        {"text": t, "weight": w} for t, w in cue.prompts
                                    ]
                                }
                            }
                        )
                    )
                    await ws.send(json.dumps({"musicGenerationConfig": cue.config}))
                    await ws.send(json.dumps({"playbackControl": "PLAY"}))
                    continue
                for chunk in msg.get("serverContent", {}).get("audioChunks", []):
                    buf += base64.b64decode(chunk["data"])
                if "error" in msg:
                    raise ScoreError(f"lyria error: {str(msg['error'])[:200]}")
            await ws.send(json.dumps({"playbackControl": "STOP"}))
    except ScoreError:
        raise
    except Exception as e:  # network, handshake or quota close; never echo the URL
        text = str(e).replace(key, "***")
        raise ScoreError(f"lyria {type(e).__name__}: {text[:200]}") from None
    return pcm_s16_to_samples(bytes(buf[:need]), 2)


# ---------------------------------------------------------------------------
# Post-processing
# ---------------------------------------------------------------------------


def _fade(x: Samples, head: float, tail: float) -> Samples:
    x = x.copy()
    h, t = int(head * SR), int(tail * SR)
    if h:
        x[:h] *= np.linspace(0, 1, h, dtype=np.float32)[:, None]
    if t:
        x[-t:] *= np.linspace(1, 0, t, dtype=np.float32)[:, None]
    return x


def cut_to_bars(x: Samples, bpm: int, beats_per_bar: int = 4, skip: float = 1.0) -> Samples:
    """Drop the first ``skip`` s (Lyria's ramp-up), then keep a whole number of bars."""
    bar = round(beats_per_bar * 60 / bpm * SR)
    x = x[int(skip * SR) :]
    n = (len(x) // bar) * bar
    return x[:n] if n else x


def finish_loop(x: Samples, bpm: int) -> Samples:
    return _fade(cut_to_bars(x, bpm), 0.02, 0.05)  # click guards only; the mixer crossfades loops


def cut_sting(x: Samples, lo: float = STING_SECONDS[0], hi: float = STING_SECONDS[1]) -> Samples:
    """Stinger from a longer take: start 0.1 s before the loudest onset, 5 s, long fade-out."""
    mono = np.abs(x).mean(axis=1)
    win = SR // 100
    env = np.sqrt(moving_average(mono.astype(np.float64) ** 2, win))
    prev = moving_average(env, SR // 4)  # slow average before
    prev = np.concatenate([np.zeros(SR // 4), prev[: -SR // 4]])
    room = len(x) - int(hi * SR)
    flux = (env - prev)[: max(room, 1)]
    at = max(0, int(np.argmax(flux)) - SR // 10)
    seg = x[at : at + int(((lo + hi) / 2) * SR)]
    return _fade(seg, 0.005, 1.5)


def drone(bpm: int, seconds: float = 24.0, seed: int = 0) -> Samples:
    """Fallback bed: low A-minor drone with a slow pulse; loops cleanly on a bar line."""
    bar = 4 * 60 / bpm
    n = round(seconds / bar) * round(bar * SR)
    t = np.arange(n) / SR
    rng = np.random.default_rng(seed)
    out = np.zeros((n, 2))
    for f, g in ((55.0, 1.0), (82.4, 0.5), (110.0, 0.4), (130.8, 0.25)):
        for ch in range(2):
            ph = rng.uniform(0, 6.28)
            out[:, ch] += g * np.sin(2 * np.pi * f * (1 + 0.0015 * (ch * 2 - 1)) * t + ph)
    out *= (0.75 + 0.25 * np.sin(2 * np.pi * t / bar))[:, None]
    return np.asarray(out / np.abs(out).max() * 0.35, dtype=np.float32)


# ---------------------------------------------------------------------------
# Critique (listening QA)
# ---------------------------------------------------------------------------

CRITIQUE_PROMPT = (
    "You are a film score supervisor. This is a music cue for a 1940s-50s film noir documentary. "
    "Intended mood: {mood}. Intended sound: {brief}. In under 120 words: list the instruments you "
    "actually hear, the genre/era it evokes, and the mood. Then flag any of: modern beat, lo-fi "
    "hip-hop, electric guitar, synthesizer, vocals, EDM. Finish with 'VERDICT: PASS' if it fits the "
    "brief and has no modern elements, else 'VERDICT: FAIL' plus the fix."
)


def critique(wav: Path, mood: str, brief: str, listen: Callable[[bytes, str, str], str]) -> str:
    from padrino.mafia2video.tts import to_mp3

    mp3 = to_mp3(wav, wav.with_suffix(".mp3"))
    return listen(mp3.read_bytes(), "audio/mp3", CRITIQUE_PROMPT.format(mood=mood, brief=brief))


# ---------------------------------------------------------------------------
# Library
# ---------------------------------------------------------------------------


def _manifest_path(lib: Path) -> Path:
    return lib / "library.json"


def load_manifest(lib: Path) -> dict[str, Any]:
    p = _manifest_path(lib)
    return json.loads(p.read_text()) if p.exists() else {}


def _record(lib: Path, cue: Cue, file: Path, source: str) -> None:
    man = load_manifest(lib)
    man[cue.mood] = {
        "file": file.name,
        "hash": cue.digest(),
        "source": source,
        "prompts": [list(p) for p in cue.prompts],
        "config": cue.config,
        "seconds": round(len(read_wav(file)[0]) / SR, 2),
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    _manifest_path(lib).write_text(json.dumps(man, indent=2, sort_keys=True))


def library_path(cue: Cue, lib: Path) -> Path:
    return lib / f"{cue.mood}-{cue.digest()}.wav"


def install_take(cue: Cue, wav: Path, lib: Path, source: str) -> Path:
    """Adopt an already-rendered take (e.g. the best of a critique round) as the library cue."""
    lib.mkdir(parents=True, exist_ok=True)
    out = library_path(cue, lib)
    x, sr = read_wav(wav)
    if sr != SR:
        raise ScoreError(f"take is {sr} Hz, library is {SR} Hz")
    write_wav(out, x, SR)
    _record(lib, cue, out, source)
    return out


def generate_cue(
    cue: Cue,
    lib: Path,
    keys: Sequence[str],
    *,
    connect: Connect = _default_connect,
    source: Callable[[str], Samples] | None = None,
) -> Path:
    """Render one cue into the library (idempotent). Tries each key until one streams."""
    out = library_path(cue, lib)
    if out.exists():
        return out
    lib.mkdir(parents=True, exist_ok=True)
    if cue.derive_from:
        assert source is not None
        x, tag = cut_sting(source(cue.derive_from)), f"cut from {cue.derive_from}"
    else:
        err = "no keys"
        for k in keys:
            try:
                raw = asyncio.run(lyria_generate(k, cue, cue.seconds, connect=connect))
                break
            except ScoreError as e:
                err = str(e)
        else:
            raise ScoreError(f"{cue.mood}: all keys failed ({err})")
        x, tag = finish_loop(raw, cue.bpm), "lyria-realtime-exp"
    write_wav(out, x, SR)
    _record(lib, cue, out, tag)
    return out


def ensure_library(
    library_dir: Path | None = None,
    *,
    cues: dict[str, Cue] | None = None,
    key_ref: str = KEY_REF,
    connect: Connect = _default_connect,
    fallback: bool = True,
    generate: bool = True,
    only: Sequence[str] | None = None,
) -> dict[str, Path]:
    """mood -> wav for every mood, generating what is missing. Falls back to a drone offline."""
    lib = (library_dir or DEFAULT_LIBRARY).expanduser()
    cues = cues or CUES
    if only is not None:
        want = set(only) | {c.derive_from for m, c in cues.items() if m in only and c.derive_from}
        cues = {m: c for m, c in cues.items() if m in want}
    try:
        keys = load_keys(key_ref) if generate else []
    except Exception:
        keys = []
    paths: dict[str, Path] = {}
    order = sorted(cues, key=lambda m: cues[m].derive_from is not None)  # sting last

    def src(mood: str) -> Samples:
        return read_wav(paths[mood])[0]

    for mood in order:
        cue = cues[mood]
        try:
            paths[mood] = generate_cue(cue, lib, keys, connect=connect, source=src)
        except (ScoreError, TTSError, KeyError, AssertionError):
            if not fallback:
                raise
            out = lib / f"{mood}-fallback.wav"
            if not out.exists():
                lib.mkdir(parents=True, exist_ok=True)
                x = drone(cue.bpm)
                write_wav(out, cut_sting(x) if cue.derive_from else x, SR)
            paths[mood] = out
    return paths


def load_cue(mood: str, library: dict[str, Path]) -> Samples:
    return read_wav(library[mood])[0]


__all__ = [
    "CUES", "Cue", "ScoreError", "critique", "drone", "ensure_library", "generate_cue",
    "install_take", "load_cue", "lyria_generate",
]  # fmt: skip
