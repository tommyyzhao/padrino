"""Voices for mafia2video: Gemini TTS over a pool of free-tier keys, plus shared WAV helpers.

``synthesize`` turns ``ClipSpec`` rows into trimmed, loudness-matched 24 kHz mono wavs. Calls are
spread round-robin over the key pool (3 requests/min/key/model on the free tier), 429s put a key
on cooldown until Google's retry time, and a per-day violation kills that key for the model.

One film uses exactly one TTS model: the same prebuilt voice sounds different on another model.
There is no fallback chain and no cross-model cache hit. When the model's quota is spent the run
stops with ``QuotaExhausted`` (a ``TTSError``); finished clips are cached, so rerunning later with
the same model resumes. A clip QA flags is never kept, never cached and never shipped.

Keys are only ever sent as the ``x-goog-api-key`` header and are scrubbed from error text.
"""

from __future__ import annotations

import base64
import hashlib
import json
import math
import os
import re
import struct
import subprocess
import threading
import time
from collections import deque
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import numpy.typing as npt

from padrino.llm.secrets import resolve_secret
from padrino.mafia2video.schema import ClipSpec

Samples = npt.NDArray[np.float32]

KEY_REF = "env:PADRINO_TTS_GEMINI_API_KEYS"
# gemini-2.5-flash-preview-tts is gone (HTTP 400), so it is not in the default chain.
DEFAULT_MODEL = "gemini-3.8-flash-tts"
MODELS = (DEFAULT_MODEL,)  # kept for callers that list the film's model; never a fallback chain
# Bump when the prompt format changes so clips made with an older one are never reused.
PROMPT_VERSION = "v2-audio-profile"
ASR_MODEL = "gemini-3.5-flash"
# Free tier is ~20 requests/day/project/model: walk down when a model is spent.
LISTEN_MODELS = (ASR_MODEL, "gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-2.5-flash")
TTS_SR = 24_000
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
DEFAULT_CACHE = Path("~/.cache/padrino/mafia2video/tts")
TARGET_LUFS = -20.0
WER_MAX = 0.25
MIN_SEC_PER_WORD = 0.25
# Leak guard (no ASR needed): a clip far longer than its word count allows is reading the prompt.
EXPECT_S_PER_WORD = 0.42
EXPECT_BASE_S = 0.4
LEAK_RATIO = 1.6
MAX_QA_RETRIES = 2
# A take that runs far too long or adds words is the model reading the prompt (or [sigh]-style
# stage directions) aloud. It is never accepted: re-roll up to LEAK_RETRIES times, else the clip
# is left missing.
LEAK_FLAGS = frozenset({"too_long", "extra_words"})
LEAK_RETRIES = 4
KEEP_S = 0.06


class TTSError(RuntimeError):
    """Synthesis failed; message never contains key material."""


class QuotaExhausted(TTSError):
    """The film's one TTS model has no quota left. Rerun with the same model to resume."""


# ---------------------------------------------------------------------------
# WAV / audio helpers (shared by score, sfx and mix)
# ---------------------------------------------------------------------------


def parse_wav(blob: bytes) -> tuple[Samples, int]:
    """RIFF bytes -> (float32 samples shaped (n, channels), rate). Tolerates streamed headers."""
    if blob[:4] != b"RIFF" or blob[8:12] != b"WAVE":
        raise ValueError("not a RIFF/WAVE file")
    pos, fmt, data = 12, None, None
    while pos + 8 <= len(blob):
        cid, size = blob[pos : pos + 4], struct.unpack("<I", blob[pos + 4 : pos + 8])[0]
        body = pos + 8
        if cid == b"fmt ":
            fmt = struct.unpack("<HHIIHH", blob[body : body + 16])
        elif cid == b"data":
            end = len(blob) if size in (0, 0xFFFFFFFF) or body + size > len(blob) else body + size
            data = blob[body:end]
            break
        pos = body + size + (size & 1)
    if fmt is None or data is None:
        raise ValueError("wav missing fmt or data chunk")
    tag, ch, rate, _, _, bits = fmt
    if tag == 3 and bits == 32:
        arr = np.frombuffer(data[: len(data) // 4 * 4], dtype="<f4").astype(np.float32)
    elif bits == 16:
        arr = np.frombuffer(data[: len(data) // 2 * 2], dtype="<i2").astype(np.float32) / 32768.0
    elif bits == 24:
        raw = np.frombuffer(data[: len(data) // 3 * 3], dtype=np.uint8).reshape(-1, 3)
        i32 = (
            raw[:, 0].astype(np.int32)
            | raw[:, 1].astype(np.int32) << 8
            | raw[:, 2].astype(np.int8).astype(np.int32) << 16
        )
        arr = i32.astype(np.float32) / 8388608.0
    elif bits == 32:
        arr = (
            np.frombuffer(data[: len(data) // 4 * 4], dtype="<i4").astype(np.float32) / 2147483648.0
        )
    else:
        raise ValueError(f"unsupported wav format tag={tag} bits={bits}")
    n = len(arr) // ch * ch
    return arr[:n].reshape(-1, ch), rate


def pcm_s16_to_samples(raw: bytes, channels: int = 1) -> Samples:
    arr = np.frombuffer(raw[: len(raw) // 2 * 2], dtype="<i2").astype(np.float32) / 32768.0
    return arr[: len(arr) // channels * channels].reshape(-1, channels)


def read_wav(path: Path) -> tuple[Samples, int]:
    return parse_wav(path.read_bytes())


def wav_bytes(data: Samples, sr: int, bits: int = 16) -> bytes:
    """float samples (n,) or (n, ch) in [-1, 1] -> PCM RIFF bytes (16 or 24 bit)."""
    x = data.reshape(len(data), -1)
    x = np.clip(x, -1.0, 1.0)
    if bits == 16:
        body = np.round(x * 32767.0).astype("<i2").tobytes()
    elif bits == 24:
        i32 = np.round(x * 8388607.0).astype("<i4").reshape(-1)
        body = np.ascontiguousarray(i32.view(np.uint8).reshape(-1, 4)[:, :3]).tobytes()
    else:
        raise ValueError("bits must be 16 or 24")
    ch = x.shape[1]
    block = ch * bits // 8
    head = struct.pack(
        "<4sI4s4sIHHIIHH4sI", b"RIFF", 36 + len(body), b"WAVE", b"fmt ", 16, 1, ch, sr,
        sr * block, block, bits, b"data", len(body),
    )  # fmt: skip
    return head + body


def write_wav(path: Path, data: Samples, sr: int, bits: int = 16) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_bytes(wav_bytes(data, sr, bits))
    tmp.replace(path)


def wav_duration(path: Path) -> float:
    data, sr = read_wav(path)
    return len(data) / sr


def resample(x: Samples, sr_in: int, sr_out: int) -> Samples:
    """FFT resample along axis 0 (clips are short and faded, so the periodic assumption is fine)."""
    if sr_in == sr_out or len(x) == 0:
        return x
    n, m = len(x), round(len(x) * sr_out / sr_in)
    spec = np.fft.rfft(x, axis=0)
    out = np.zeros((m // 2 + 1, x.shape[1]), dtype=spec.dtype)
    k = min(len(spec), len(out))
    out[:k] = spec[:k]
    return np.asarray(np.fft.irfft(out, n=m, axis=0) * (m / n), dtype=np.float32)


def lufs(x: Samples, sr: int) -> float | None:
    """Integrated loudness (ITU BS.1770 via ffmpeg ebur128); None when too short to gate."""
    x = x.reshape(len(x), -1)
    proc = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-f", "f32le", "-ar", str(sr), "-ac",
         str(x.shape[1]), "-i", "-", "-af", "ebur128", "-f", "null", "-"],
        input=np.ascontiguousarray(x, dtype="<f4").tobytes(),
        capture_output=True, check=False,
    )  # fmt: skip
    hits = re.findall(r"^\s+I:\s+(-?[\d.]+) LUFS", proc.stderr.decode(errors="replace"), re.M)
    if not hits:
        return None
    val = float(hits[-1])
    return val if val > -69.0 else None


def to_mp3(wav: Path, mp3: Path) -> Path:
    """Small mono-ish mp3 downmix for listening critiques."""
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav), "-ac", "1", "-ar", "24000",
         "-b:a", "64k", str(mp3)],
        check=True,
    )  # fmt: skip
    return mp3


def moving_average(x: npt.NDArray[np.float64], k: int) -> npt.NDArray[np.float64]:
    """Centred box average (edge-padded), O(n) via cumsum; same length as ``x``."""
    k = max(1, k)
    padded = np.pad(x, (k // 2, k - 1 - k // 2), mode="edge")
    c = np.concatenate([[0.0], np.cumsum(padded, dtype=np.float64)])
    return np.asarray((c[k:] - c[:-k]) / k)


def _rms_frames(x: Samples, win: int) -> npt.NDArray[np.float64]:
    mono = x.reshape(len(x), -1).mean(axis=1).astype(np.float64)
    n = len(mono) // win
    if n == 0:
        return np.array([float(np.sqrt(np.mean(mono**2))) if len(mono) else 0.0])
    return np.asarray(np.sqrt((mono[: n * win].reshape(n, win) ** 2).mean(axis=1)))


def trim_silence(x: Samples, sr: int, keep_s: float = KEEP_S, floor_db: float = -40.0) -> Samples:
    """Drop leading/trailing silence (below peak - 40 dB), keeping ``keep_s`` either side."""
    win = max(1, sr // 100)
    rms = _rms_frames(x, win)
    if rms.max() <= 0:
        return x
    live = np.nonzero(rms > rms.max() * 10 ** (floor_db / 20))[0]
    lo = max(0, int(live[0]) * win - round(keep_s * sr))
    hi = min(len(x), (int(live[-1]) + 1) * win + round(keep_s * sr))
    return x[lo:hi]


def normalize_loudness(x: Samples, sr: int, target: float = TARGET_LUFS) -> Samples:
    """Scale to ``target`` LUFS integrated, capped so the peak stays under -1 dBFS."""
    level = lufs(x, sr)
    if level is None:  # too short to gate: fall back to active-frame RMS (-23 dBFS ~ -20 LUFS)
        rms = _rms_frames(x, max(1, sr // 100))
        act = rms[rms > rms.max() * 0.03] if rms.max() > 0 else rms
        level = 20 * math.log10(max(float(np.sqrt((act**2).mean())), 1e-6)) + 3.0
    gain = 10 ** ((target - level) / 20)
    peak = float(np.abs(x).max())
    if peak > 0:
        gain = min(gain, 0.891 / peak)
    return np.asarray(x * gain, dtype=np.float32)


def envelope(path: Path, fps: int) -> tuple[float, ...]:
    """Per-video-frame RMS loudness normalised so the loudest frame is 1.0 (3 decimals)."""
    data, sr = read_wav(path)
    rms = _rms_frames(data, max(1, round(sr / fps)))
    peak = float(rms.max()) if len(rms) else 0.0
    if peak <= 0:
        return tuple(0.0 for _ in rms)
    return tuple(round(float(v) / peak, 3) for v in rms)


# ---------------------------------------------------------------------------
# Key pool + Gemini transport
# ---------------------------------------------------------------------------


class Exhausted(Exception):
    """Every key is dead for this model (daily quota)."""


class Rejected(Exception):
    """The model refused the request (4xx other than quota)."""


@dataclass
class KeyPool:
    """Round-robin over keys with a per-(key, model) sliding window, cooldowns and dead marks."""

    keys: Sequence[str]
    per_min: int = 3
    clock: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _sent: dict[tuple[int, str], deque[float]] = field(default_factory=dict)
    _until: dict[tuple[int, str], float] = field(default_factory=dict)
    _dead: set[tuple[int, str]] = field(default_factory=set)
    _uses: dict[int, int] = field(default_factory=dict)
    requests: int = 0

    def acquire(self, model: str) -> int:
        """Reserve a request slot; blocks until some key may send. Raises Exhausted if none can."""
        while True:
            with self._lock:
                alive = [i for i in range(len(self.keys)) if (i, model) not in self._dead]
                if not alive:
                    raise Exhausted(model)
                now = self.clock()
                ready: list[tuple[float, int, int]] = []
                for i in alive:
                    sent = self._sent.setdefault((i, model), deque())
                    at = self._until.get((i, model), 0.0)
                    if len(sent) >= self.per_min:
                        at = max(at, sent[-self.per_min] + 60.5)
                    ready.append((max(at, 0.0), self._uses.get(i, 0), i))
                at, _, pick = min(ready)
                if at <= now:
                    self._sent[(pick, model)].append(now)
                    self._uses[pick] = self._uses.get(pick, 0) + 1
                    self.requests += 1
                    return pick
                wait = at - now
            self.sleep(min(wait, 1.0))

    def cooldown(self, idx: int, model: str, seconds: float) -> None:
        with self._lock:
            self._until[(idx, model)] = max(
                self._until.get((idx, model), 0.0), self.clock() + seconds
            )

    def kill(self, idx: int, model: str) -> None:
        with self._lock:
            self._dead.add((idx, model))


def parse_quota(status: int, body: Any) -> tuple[float, bool]:
    """429 body -> (retry_after_seconds, per_day_violation)."""
    retry, per_day = 30.0, False
    err = body.get("error", {}) if isinstance(body, dict) else {}
    for d in err.get("details", []) or []:
        kind = str(d.get("@type", ""))
        if kind.endswith("QuotaFailure"):
            per_day |= any("PerDay" in str(v.get("quotaId", "")) for v in d.get("violations", []))
        elif kind.endswith("RetryInfo"):
            m = re.match(r"([\d.]+)s", str(d.get("retryDelay", "")))
            if m:
                retry = float(m.group(1))
    m2 = re.search(r"retry in ([\d.]+)s", str(err.get("message", "")))
    if m2:
        retry = max(retry if "RetryInfo" in str(err) else 0.0, float(m2.group(1)))
    return retry + 1.0, per_day


def load_keys(key_ref: str = KEY_REF) -> list[str]:
    return [k.strip() for k in resolve_secret(key_ref).split(",") if k.strip()]


class Gemini:
    """generateContent over a KeyPool. Thread-safe."""

    def __init__(
        self,
        pool: KeyPool,
        client: httpx.Client | None = None,
        *,
        sleep: Callable[[float], None] | None = None,
    ) -> None:
        self.pool = pool
        self.client = client or httpx.Client(timeout=180.0)
        self._sleep = sleep or (lambda d: time.sleep(d))  # late-bound so tests can patch it

    def _scrub(self, text: str) -> str:
        for k in self.pool.keys:
            text = text.replace(k, "***")
        return text[:300]

    def generate(self, model: str, body: dict[str, Any], *, tries: int = 4) -> dict[str, Any]:
        url = GEMINI_URL.format(model=model)
        transient = 0
        while True:
            idx = self.pool.acquire(model)
            try:
                resp = self.client.post(
                    url, json=body, headers={"x-goog-api-key": self.pool.keys[idx]}
                )
            except httpx.HTTPError as e:
                transient += 1
                if transient >= tries:
                    raise TTSError(f"{model}: transport failure {type(e).__name__}") from None
                self._sleep(2.0 * transient)
                continue
            if resp.status_code == 200:
                out: dict[str, Any] = resp.json()
                return out
            try:
                payload = resp.json()
            except ValueError:
                payload = None
            if resp.status_code == 429:
                retry, per_day = parse_quota(429, payload)
                if per_day or retry > 120.0:  # hours-long waits are daily quota in disguise
                    self.pool.kill(idx, model)
                else:
                    self.pool.cooldown(idx, model, retry)
                continue
            msg = self._scrub(resp.text)
            if resp.status_code in (401, 403, 404):  # key/project cannot use this model
                self.pool.kill(idx, model)
                continue
            if resp.status_code >= 500:
                transient += 1
                if transient >= tries:
                    raise TTSError(f"{model}: HTTP {resp.status_code}: {msg}")
                self._sleep(2.0 * transient)
                continue
            raise Rejected(f"{model}: HTTP {resp.status_code}: {msg}")

    def listen(
        self, audio: bytes, mime: str, prompt: str, *, models: Sequence[str] = LISTEN_MODELS
    ) -> str:
        """Ask a multimodal model about audio; falls down ``models`` as daily quotas run out."""
        body = {
            "contents": [
                {
                    "parts": [
                        {
                            "inlineData": {
                                "mimeType": mime,
                                "data": base64.b64encode(audio).decode(),
                            }
                        },
                        {"text": prompt},
                    ]
                }
            ]
        }
        for model in models:
            try:
                data = self.generate(model, body)
            except (Exhausted, Rejected, TTSError):
                continue
            try:
                parts = data["candidates"][0]["content"]["parts"]
                return "".join(str(p.get("text", "")) for p in parts).strip()
            except (KeyError, IndexError, TypeError):
                continue
        raise TTSError("no listening model available (quota or empty replies)")


# ---------------------------------------------------------------------------
# QA
# ---------------------------------------------------------------------------


def norm_words(text: str) -> list[str]:
    t = text.lower().replace("\u2019", "'").replace("\u2026", " ")
    return re.findall(r"[a-z0-9']+", t)


def wer_detail(ref: str, hyp: str) -> tuple[int, int, int]:
    """(word errors, inserted words, reference words) by edit distance. Insertions = extra speech."""
    r, h = norm_words(ref), norm_words(hyp)
    prev = [(j, j) for j in range(len(h) + 1)]  # (cost, insertions so far)
    for i, rw in enumerate(r, 1):
        cur = [(i, 0)]
        for j, hw in enumerate(h, 1):
            sub = (prev[j - 1][0] + (rw != hw), prev[j - 1][1])
            dele = (prev[j][0] + 1, prev[j][1])
            ins = (cur[j - 1][0] + 1, cur[j - 1][1] + 1)
            cur.append(min(sub, dele, ins))
        prev = cur
    return prev[-1][0], prev[-1][1], len(r)


def wer(ref: str, hyp: str) -> float:
    errors, _, n = wer_detail(ref, hyp)
    return (errors / n) if n else (0.0 if not norm_words(hyp) else 1.0)


def _cut_off(raw: Samples) -> bool:
    """True when the untrimmed audio is still loud in its last 20 ms (clipped mid-word)."""
    win = max(1, TTS_SR // 50)
    if len(raw) < win * 4:
        return True
    peak = float(np.abs(raw).max())
    tail = float(np.sqrt(np.mean(raw[-win:].astype(np.float64) ** 2)))
    return peak > 0 and tail > peak * 10 ** (-26 / 20)


def duration_limits(text: str) -> tuple[float, float]:
    """(min, max) plausible seconds for ``text``; max is the ASR-free leak guard."""
    words = max(1, len(norm_words(text)))
    return words * MIN_SEC_PER_WORD, (words * EXPECT_S_PER_WORD + EXPECT_BASE_S) * LEAK_RATIO


def assess(duration: float, text: str, w: float | None, ins: int, cut: bool) -> list[str]:
    """Problems with a take; empty = fine. Duration checks need no ASR."""
    lo, hi = duration_limits(text)
    flags = []
    if cut:
        flags.append("cut_off")
    if duration < lo:
        flags.append("too_fast")
    if duration > hi:
        flags.append("too_long")  # style/prompt text spoken aloud, or a runaway clip
    if w is not None and w > WER_MAX:
        flags.append("wer")
    if w is not None and ins >= 3 and ins / max(1, len(norm_words(text))) > 0.2:
        flags.append("extra_words")
    return flags


def _score(duration: float, text: str, w: float | None, flags: list[str]) -> float:
    _, hi = duration_limits(text)
    return (w if w is not None else 0.3) + len(flags) + max(0.0, duration / hi - 1.0)


ASR_PROMPT = "Transcribe this speech verbatim. Output only the spoken words, nothing else."


# ---------------------------------------------------------------------------
# Providers
# ---------------------------------------------------------------------------


def _decode_inline(data: dict[str, Any]) -> Samples:
    """First inlineData of a generateContent reply -> 24 kHz mono samples (WAV or raw L16)."""
    try:
        parts = data["candidates"][0]["content"]["parts"]
        inline = next(p["inlineData"] for p in parts if "inlineData" in p)
        blob = base64.b64decode(inline["data"])
    except (KeyError, IndexError, StopIteration, TypeError, ValueError):
        raise TTSError("no audio in reply") from None
    if blob[:4] == b"RIFF":
        x, sr = parse_wav(blob)
    else:
        m = re.search(r"rate=(\d+)", str(inline.get("mimeType", "")))
        x, sr = pcm_s16_to_samples(blob), int(m.group(1)) if m else TTS_SR
    mono = x.mean(axis=1, keepdims=True).astype(np.float32)
    return resample(mono, sr, TTS_SR)


def tts_prompt(style: str, text: str) -> str:
    """AI Studio's structured format. A bare ``[style]`` prefix was read aloud by 3.8-flash-tts."""
    profile = f"# AUDIO PROFILE\nA {style}.\n" if style else ""
    return (
        f"{profile}## DIRECTOR'S NOTES\nPace: natural and steady. Speak only the transcript.\n"
        f"## TRANSCRIPT\n{text}"
    )


def gemini_tts(gem: Gemini, model: str, voice: str, style: str, text: str) -> Samples:
    prompt = tts_prompt(style, text)
    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}},
        },
    }
    last = "no audio"
    for _ in range(3):  # TTS models sometimes answer 200 with text only
        try:
            return _decode_inline(gem.generate(model, body))
        except TTSError as e:
            last = str(e)
    raise TTSError(f"{model}: {last}")


def gcp_tts(
    client: httpx.Client,
    voice: str,
    text: str,
    *,
    project: str,
    token: Callable[[], str] | None = None,
) -> Samples:
    """Cloud TTS v1 Chirp 3 HD. Style direction is not supported, so only the text is sent."""
    tok = (token or _gcloud_token)()
    resp = client.post(
        "https://texttospeech.googleapis.com/v1/text:synthesize",
        headers={"Authorization": f"Bearer {tok}", "x-goog-user-project": project},
        json={
            "input": {"text": text},
            "voice": {"languageCode": "en-US", "name": f"en-US-Chirp3-HD-{voice}"},
            "audioConfig": {"audioEncoding": "LINEAR16", "sampleRateHertz": TTS_SR},
        },
    )
    if resp.status_code != 200:
        raise TTSError(f"gcp: HTTP {resp.status_code}")
    try:
        x, sr = parse_wav(base64.b64decode(resp.json()["audioContent"]))
    except (KeyError, ValueError):
        raise TTSError("gcp: bad audioContent") from None
    return resample(x.mean(axis=1, keepdims=True).astype(np.float32), sr, TTS_SR)


def _gcloud_token() -> str:
    proc = subprocess.run(
        ["gcloud", "auth", "application-default", "print-access-token"],
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    if proc.returncode != 0 or not proc.stdout.strip():
        raise TTSError("gcp: ADC token unavailable")
    return proc.stdout.strip()


# ---------------------------------------------------------------------------
# synthesize
# ---------------------------------------------------------------------------


def cache_key(model: str, voice: str, style: str, text: str) -> str:
    return hashlib.sha256(
        json.dumps([PROMPT_VERSION, model, voice, style, text]).encode()
    ).hexdigest()


def _finish(raw: Samples) -> Samples:
    return normalize_loudness(trim_silence(raw, TTS_SR), TTS_SR)


def synthesize(
    specs: Sequence[ClipSpec],
    out_dir: Path,
    *,
    key_ref: str = KEY_REF,
    models: Sequence[str] = MODELS,
    cache_dir: Path | None = None,
    qa: bool = True,
    retries: int = MAX_QA_RETRIES,
    provider: str = "gemini",
    gcp_project: str | None = None,
    client: httpx.Client | None = None,
    pool: KeyPool | None = None,
    gcp_token: Callable[[], str] | None = None,
) -> dict[str, Path]:
    """Synthesize every spec to ``out_dir/{id}.wav`` (24 kHz mono s16, trimmed, ~-20 LUFS).

    Cached clips never hit the API. New clips are ASR-checked when ``qa`` is set and re-rolled up
    to ``retries`` times when the word error rate, pace or tail looks wrong; the best attempt is kept.
    Writes ``tts-report.json`` (no keys) beside the wavs.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    cache = (cache_dir or DEFAULT_CACHE).expanduser()
    cache.mkdir(parents=True, exist_ok=True)
    chain = tuple(models) if provider == "gemini" else ("gcp-chirp3-hd",)
    if len(chain) != 1:
        raise TTSError(f"exactly one TTS model per film (got {len(chain)}): mixed timbres")
    model = chain[0]
    _pin_model(out_dir, model)
    halted = threading.Event()  # set when the model's quota is spent: stop spending requests
    http = client or httpx.Client(timeout=180.0)
    gem: Gemini | None = None
    if provider == "gemini":
        gem = Gemini(pool or KeyPool(load_keys(key_ref)), http)
    elif provider == "gcp":
        gcp_project = gcp_project or os.environ.get("PADRINO_TTS_GCP_PROJECT")
        if not gcp_project:
            raise TTSError("gcp provider needs gcp_project or PADRINO_TTS_GCP_PROJECT")
    else:
        raise TTSError(f"unknown provider {provider!r}")

    def render(model: str, spec: ClipSpec) -> Samples:
        if gem is None:
            assert gcp_project is not None
            return gcp_tts(http, spec.voice, spec.text, project=gcp_project, token=gcp_token)
        return gemini_tts(gem, model, spec.voice, spec.style, spec.text)

    def listen_wer(samples: Samples, text: str) -> tuple[float | None, int]:
        if gem is None or not qa:
            return None, 0
        try:
            heard = gem.listen(wav_bytes(samples, TTS_SR), "audio/wav", ASR_PROMPT)
        except (TTSError, Rejected, Exhausted):
            return None, 0  # unverified, never a pass
        errors, ins, n = wer_detail(text, heard)
        return round(errors / max(1, n), 3), ins

    def new_clip(spec: ClipSpec) -> tuple[Samples, dict[str, Any]]:
        best: tuple[float, Samples, dict[str, Any]] | None = None
        errors: list[str] = []
        attempt, budget, last_flags = 0, retries + 1, []
        while attempt < budget:
            attempt += 1
            if halted.is_set():
                raise QuotaExhausted(f"clip {spec.id}: not attempted, quota exhausted")
            try:
                raw = render(model, spec)
            except Exhausted:
                halted.set()
                raise QuotaExhausted(f"clip {spec.id}: {model} quota exhausted") from None
            except (Rejected, TTSError) as e:
                errors.append(f"{model}: {type(e).__name__} {e}")
                break
            final = _finish(raw)
            dur = len(final) / TTS_SR
            w, ins = listen_wer(final, spec.text)
            flags = last_flags = assess(dur, spec.text, w, ins, _cut_off(raw))
            leaky = bool(LEAK_FLAGS & set(flags))
            if leaky:
                budget = max(budget, LEAK_RETRIES + 1)
                continue  # never kept, whatever its score
            qa_state = "skipped" if not qa or gem is None else ("unverified" if w is None else "ok")
            if flags:
                continue  # a flagged take is never kept: re-roll, else the clip stays missing
            meta = {
                "model": model, "wer": w, "insertions": ins, "flags": flags, "qa": qa_state,
                "attempts": attempt,
            }  # fmt: skip
            sc = _score(dur, spec.text, w, flags)
            if best is None or sc < best[0]:
                best = (sc, final, meta)
            if not flags:
                break
        if best is None:
            why = f"every take flagged by QA ({last_flags})" if last_flags else "the model failed"
            raise TTSError(f"clip {spec.id}: {why} {'; '.join(errors)[:300]}".strip())
        best[2]["attempts"] = attempt
        return best[1], best[2]

    def one(key: tuple[str, str, str]) -> tuple[Samples, dict[str, Any]]:
        voice, style, text = key
        ck = cache / f"{cache_key(model, voice, style, text)}.wav"  # this film's model only
        if ck.exists():
            meta_p = ck.with_suffix(".json")
            # No sidecar means the clip's QA outcome is unknown (crash between wav and json).
            meta = (
                json.loads(meta_p.read_text())
                if meta_p.exists()
                else {"model": model, "qa": "unverified"}
            )
            if meta.get("qa") != "flagged" and meta.get("model", model) == model:
                data, _ = read_wav(ck)
                return data, {**meta, "cache_hit": True}
        spec = next(s for s in specs if (s.voice, s.style, s.text) == key)
        final, meta = new_clip(spec)
        ck = cache / f"{cache_key(meta['model'], voice, style, text)}.wav"
        write_wav(ck, final, TTS_SR)
        ck.with_suffix(".json").write_text(json.dumps(meta, sort_keys=True))
        return final, {**meta, "cache_hit": False}

    uniq = list(dict.fromkeys((s.voice, s.style, s.text) for s in specs))
    workers = max(1, min(len(uniq), 2 * (len(gem.pool.keys) if gem else 2)))
    results: dict[tuple[str, str, str], tuple[Samples, dict[str, Any]]] = {}
    failed: dict[str, str] = {}

    def attempt_one(key: tuple[str, str, str]) -> None:
        try:
            results[key] = one(key)
        except TTSError as e:  # keep going: finished clips are cached, a rerun resumes
            failed[next(s.id for s in specs if (s.voice, s.style, s.text) == key)] = str(e)[:300]

    with ThreadPoolExecutor(max_workers=workers) as ex:
        list(ex.map(attempt_one, uniq))

    paths: dict[str, Path] = {}
    report: dict[str, Any] = {}
    for s in specs:
        if (s.voice, s.style, s.text) not in results:
            report[s.id] = {"qa": "missing", "error": failed.get(s.id, "failed"), "text": s.text}
            continue
        samples, meta = results[(s.voice, s.style, s.text)]
        p = out_dir / f"{s.id}.wav"
        write_wav(p, samples, TTS_SR)
        paths[s.id] = p
        dur = len(samples) / TTS_SR
        report[s.id] = {
            "model": meta.get("model"),
            "voice": s.voice,
            "duration": round(dur, 3),
            "words_per_s": round(len(norm_words(s.text)) / dur, 2) if dur else 0.0,
            "wer": meta.get("wer"),
            "insertions": meta.get("insertions", 0),
            "qa": meta.get("qa", "skipped"),
            "flags": meta.get("flags", []),
            "attempts": meta.get("attempts", 1),
            "cache_hit": meta["cache_hit"],
            "text": s.text,
        }
    (out_dir / "tts-report.json").write_text(json.dumps(report, indent=2, sort_keys=True))
    if any(r.get("qa") == "missing" for r in report.values()):
        miss = [k for k, r in report.items() if r.get("qa") == "missing"]
        if halted.is_set():
            raise QuotaExhausted(
                f"{model} quota exhausted with {len(miss)} of {len(specs)} clips left; finished "
                f"clips are cached. Rerun with the same model ({model}) to resume. First: {miss[:5]}"
            )
        raise TTSError(
            f"{len(miss)} of {len(specs)} clips not synthesized (quota?); rerun to resume from "
            f"cache. First: {miss[:5]}"
        )
    return paths


def _pin_model(out_dir: Path, model: str) -> None:
    """Record the film's model in ``out_dir``; refuse to mix in clips from another model."""
    pin = out_dir / "tts-model.json"
    if pin.exists():
        have = json.loads(pin.read_text()).get("model")
        if have != model:
            raise TTSError(
                f"{out_dir} holds clips from {have!r}, not {model!r}: one model per film. "
                "Use a fresh clips directory or the original model."
            )
    else:
        pin.write_text(json.dumps({"model": model}))


def assert_shippable(out_dir: Path, *, allow_unverified: bool = False) -> None:
    """Raise ``TTSError`` unless every clip in ``tts-report.json`` is safe to ship.

    Missing and flagged clips never ship; unverified ones (ASR was down) need ``allow_unverified``
    or a ``verify`` pass first. One model only.
    """
    report: dict[str, Any] = json.loads((out_dir / "tts-report.json").read_text())
    bad = {"missing", "flagged"} | (set() if allow_unverified else {"unverified"})
    blocked = sorted(k for k, r in report.items() if r.get("qa") in bad)
    if blocked:
        raise TTSError(
            f"{len(blocked)} clips blocked by QA (missing/flagged/unverified): {blocked[:8]}"
        )
    models = {r.get("model") for r in report.values()}
    if len(models) > 1:
        raise TTSError(f"clips from several TTS models {sorted(map(str, models))}: mixed timbres")


def verify(
    out_dir: Path,
    *,
    key_ref: str = KEY_REF,
    client: httpx.Client | None = None,
    pool: KeyPool | None = None,
) -> dict[str, str]:
    """Re-run ASR on every clip the report marks ``unverified``; returns clip id -> new qa state.

    Updates ``tts-report.json`` in place.
    """
    rp = out_dir / "tts-report.json"
    report: dict[str, Any] = json.loads(rp.read_text())
    gem = Gemini(pool or KeyPool(load_keys(key_ref)), client or httpx.Client(timeout=180.0))
    states: dict[str, str] = {}
    for cid, row in report.items():
        if row.get("qa") != "unverified":
            continue
        wav = out_dir / f"{cid}.wav"
        samples, _ = read_wav(wav)
        try:
            heard = gem.listen(wav_bytes(samples, TTS_SR), "audio/wav", ASR_PROMPT)
        except (TTSError, Rejected, Exhausted):
            continue
        errors, ins, n = wer_detail(row["text"], heard)
        w = round(errors / max(1, n), 3)
        flags = assess(len(samples) / TTS_SR, row["text"], w, ins, False)
        row.update(
            {"wer": w, "insertions": ins, "flags": flags, "qa": "flagged" if flags else "ok"}
        )
        states[cid] = row["qa"]
    rp.write_text(json.dumps(report, indent=2, sort_keys=True))
    return states
