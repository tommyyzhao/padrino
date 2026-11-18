"""Audio lane: wav helpers, TTS key pool + quota parsing, SFX determinism, mix on a fake library.

No network. Gemini/Lyria transports are faked; the one ffmpeg call is the loudnorm master.
"""

from __future__ import annotations

import base64
import json
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import pytest

from padrino.mafia2video import mix, score, sfx
from padrino.mafia2video.schema import ClipSpec
from padrino.mafia2video.tts import (
    Exhausted,
    Gemini,
    KeyPool,
    QuotaExhausted,
    Rejected,
    TTSError,
    assess,
    duration_limits,
    envelope,
    gemini_tts,
    parse_quota,
    parse_wav,
    synthesize,
    tts_prompt,
    verify,
    wav_bytes,
    wav_duration,
    wer,
    wer_detail,
)

SR = 24_000


def _tone(seconds: float, sr: int = SR, freq: float = 220.0) -> np.ndarray:
    t = np.arange(int(seconds * sr)) / sr
    return (0.1 * np.sin(2 * np.pi * freq * t)).astype(np.float32)[:, None]


def _silence_then_tone() -> np.ndarray:
    return np.concatenate(
        [np.zeros((SR, 1), np.float32), _tone(1.0), np.zeros((SR, 1), np.float32)]
    )


# ---------------------------------------------------------------------------
# wav + QA helpers
# ---------------------------------------------------------------------------


def test_wav_roundtrip_16_and_24(tmp_path: Path) -> None:
    x = _tone(0.5)
    for bits in (16, 24):
        data, sr = parse_wav(wav_bytes(x, SR, bits))
        assert sr == SR and data.shape == x.shape
        assert float(np.max(np.abs(data - x))) < (2 / 32767 if bits == 16 else 1e-5)
    p = tmp_path / "a.wav"
    from padrino.mafia2video.tts import write_wav

    write_wav(p, x, SR)
    assert math.isclose(wav_duration(p), 0.5, abs_tol=1 / SR)
    env = envelope(p, 10)
    assert len(env) == 5 and max(env) == 1.0 and all(0.0 <= v <= 1.0 for v in env)


def test_trim_and_loudness(tmp_path: Path) -> None:
    from padrino.mafia2video.tts import normalize_loudness, trim_silence, write_wav

    trimmed = trim_silence(_silence_then_tone(), SR)
    assert 0.9 < len(trimmed) / SR < 1.2  # 1 s tone + the kept 60 ms either side
    out = normalize_loudness(trimmed, SR)
    p = tmp_path / "n.wav"
    write_wav(p, out, SR)
    assert float(np.max(np.abs(out))) <= 0.9


def test_wer() -> None:
    assert wer("Seven strangers sat down.", "seven strangers sat down") == 0.0
    assert math.isclose(wer("one two three four", "one two four"), 0.25)
    assert wer("hello", "goodbye") == 1.0


# ---------------------------------------------------------------------------
# key pool + transport
# ---------------------------------------------------------------------------


def test_pool_round_robin_window_and_death() -> None:
    clock = {"t": 0.0}
    slept: list[float] = []

    def fake_sleep(d: float) -> None:
        slept.append(d)
        clock["t"] += d

    pool = KeyPool(["a", "b"], per_min=5, clock=lambda: clock["t"], sleep=fake_sleep)
    got = [pool.acquire("m") for _ in range(4)]
    assert got == [0, 1, 0, 1]  # least-used wins, so keys alternate
    pool.cooldown(0, "m", 10.0)
    pool.kill(1, "m")
    clock["t"] = 5.0
    assert pool.acquire("m") == 0 and sum(slept) == 5.0  # waited out the cooldown
    pool.kill(0, "m")
    try:
        pool.acquire("m")
    except Exhausted:
        pass
    else:
        raise AssertionError("dead model must raise Exhausted")


def test_parse_quota() -> None:
    body = {
        "error": {
            "message": "Please retry in 18.1s",
            "details": [
                {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "18.1s"},
                {
                    "@type": "type.googleapis.com/google.rpc.QuotaFailure",
                    "violations": [
                        {"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}
                    ],
                },
            ],
        }
    }
    retry, per_day = parse_quota(429, body)
    assert per_day and retry > 18.1


def test_gemini_tts_sniffs_wav_and_raw_pcm(tmp_path: Path) -> None:
    tone = wav_bytes(_tone(0.3), SR)

    def handler(req: httpx.Request) -> httpx.Response:
        assert req.headers["x-goog-api-key"] == "k1" and b"key=" not in req.url.query
        text = json.loads(req.content)["contents"][0]["parts"][0]["text"]
        blob = tone if "wav" in text else (_tone(0.3) * 32767).astype("<i2").tobytes()
        mime = "audio/wav" if "wav" in text else "audio/L16;rate=24000"
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "inlineData": {
                                        "mimeType": mime,
                                        "data": base64.b64encode(blob).decode(),
                                    }
                                }
                            ]
                        }
                    }
                ]
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    gem = Gemini(KeyPool(["k1"]), client, sleep=lambda _: None)
    for style in ("wav voice", "pcm voice"):
        out = gemini_tts(gem, "gemini-3.8-flash-tts", "Charon", style, "hello")
        assert out.shape[1] == 1 and abs(len(out) - 0.3 * SR) < 5


def _tts_ok(blob: bytes) -> httpx.Response:
    data = base64.b64encode(blob).decode()
    part = {"inlineData": {"mimeType": "audio/wav", "data": data}}
    return httpx.Response(200, json={"candidates": [{"content": {"parts": [part]}}]})


def _spec(cid: str = "c1", text: str = "hello there friend") -> ClipSpec:
    return ClipSpec(
        id=cid, beat_id="b", speaker="narrator", channel="narration", voice="Charon",
        style="weary", text=text,
    )  # fmt: skip


def test_quota_exhaustion_stops_resumably_with_no_model_fallback(tmp_path: Path) -> None:
    seen: list[str] = []
    quota = {
        "error": {
            "message": "retry in 1.0s",
            "details": [
                {
                    "@type": "type.googleapis.com/google.rpc.QuotaFailure",
                    "violations": [
                        {"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}
                    ],
                }
            ],
        }
    }
    state = {"spent": True}
    tone = np.concatenate([_tone(1.2), np.zeros((SR // 2, 1), np.float32)])

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req.url.path.split("/")[3].split(":")[0])
        return httpx.Response(429, json=quota) if state["spent"] else _tts_ok(wav_bytes(tone, SR))

    client = httpx.Client(transport=httpx.MockTransport(handler))
    kw: dict[str, Any] = {"cache_dir": tmp_path / "cache", "qa": False, "client": client}
    with pytest.raises(QuotaExhausted, match="Rerun with the same model"):
        synthesize([_spec()], tmp_path, models=("m-a",), pool=KeyPool(["k1"]), **kw)
    assert set(seen) == {"m-a"}  # never tried another model
    state["spent"] = False  # quota comes back: same model resumes
    paths = synthesize([_spec()], tmp_path, models=("m-a",), pool=KeyPool(["k1"]), **kw)
    assert paths["c1"].exists()
    assert json.loads((tmp_path / "tts-report.json").read_text())["c1"]["model"] == "m-a"


def test_one_model_per_film_and_no_cross_model_cache_hit(tmp_path: Path) -> None:
    seen: list[str] = []
    tone = np.concatenate([_tone(1.2), np.zeros((SR // 2, 1), np.float32)])

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req.url.path.split("/")[3].split(":")[0])
        return _tts_ok(wav_bytes(tone, SR))

    client = httpx.Client(transport=httpx.MockTransport(handler))
    kw: dict[str, Any] = {"cache_dir": tmp_path / "cache", "qa": False, "client": client}
    with pytest.raises(TTSError, match="exactly one TTS model"):
        synthesize([_spec()], tmp_path / "x", models=("m-a", "m-b"), pool=KeyPool(["k"]), **kw)
    synthesize([_spec()], tmp_path / "a", models=("m-a",), pool=KeyPool(["k"]), **kw)
    seen.clear()
    synthesize([_spec()], tmp_path / "b", models=("m-b",), pool=KeyPool(["k"]), **kw)
    assert seen == ["m-b"]  # a clip cached under m-a is not reused by a film on m-b
    with pytest.raises(TTSError, match="one model per film"):  # clips dir is pinned to its model
        synthesize([_spec()], tmp_path / "a", models=("m-b",), pool=KeyPool(["k"]), **kw)


def test_cached_clip_without_sidecar_is_unverified_and_blocks_shipping(tmp_path: Path) -> None:
    from padrino.mafia2video.tts import assert_shippable, cache_key

    tone = np.concatenate([_tone(1.2), np.zeros((SR // 2, 1), np.float32)])
    spec = _spec()
    cache = tmp_path / "cache"
    cache.mkdir()
    clip = cache / f"{cache_key('m-a', spec.voice, spec.style, spec.text)}.wav"
    clip.write_bytes(wav_bytes(tone, SR))
    client = httpx.Client(transport=httpx.MockTransport(lambda r: _tts_ok(wav_bytes(tone, SR))))
    synthesize(
        [spec], tmp_path / "out", models=("m-a",), cache_dir=cache, qa=False, client=client,
        pool=KeyPool(["k"]),
    )  # fmt: skip
    report = json.loads((tmp_path / "out" / "tts-report.json").read_text())
    assert report["c1"]["cache_hit"] is True
    assert report["c1"]["qa"] == "unverified"
    with pytest.raises(TTSError, match="blocked by QA"):
        assert_shippable(tmp_path / "out")
    assert_shippable(tmp_path / "out", allow_unverified=True)


def test_flagged_clip_never_ships(tmp_path: Path) -> None:
    from padrino.mafia2video.tts import assert_shippable

    rp = tmp_path / "tts-report.json"
    row = {"model": "m", "qa": "ok", "flags": []}
    rp.write_text(json.dumps({"a": row, "b": {**row, "qa": "flagged", "flags": ["wer"]}}))
    with pytest.raises(TTSError, match="blocked by QA"):
        assert_shippable(tmp_path)
    rp.write_text(json.dumps({"a": row, "b": {**row, "qa": "unverified"}}))
    with pytest.raises(TTSError, match="blocked by QA"):
        assert_shippable(tmp_path)
    assert_shippable(tmp_path, allow_unverified=True)
    rp.write_text(json.dumps({"a": row, "b": {**row, "model": "other"}}))
    with pytest.raises(TTSError, match="mixed timbres"):
        assert_shippable(tmp_path)
    rp.write_text(json.dumps({"a": row}))
    assert_shippable(tmp_path)


def test_abruptly_cut_take_is_flagged_and_left_missing(tmp_path: Path) -> None:
    abrupt = _tone(0.8)  # speech running to the last sample is a cut-off take
    client = httpx.Client(transport=httpx.MockTransport(lambda r: _tts_ok(wav_bytes(abrupt, SR))))
    with pytest.raises(TTSError, match="clips not synthesized"):
        synthesize(
            [_spec()], tmp_path, models=("m",), cache_dir=tmp_path / "c", qa=False, retries=1,
            client=client, pool=KeyPool(["k"], per_min=1000),
        )  # fmt: skip
    assert json.loads((tmp_path / "tts-report.json").read_text())["c1"]["qa"] == "missing"


def test_gcp_provider(tmp_path: Path) -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        assert req.headers["x-goog-user-project"] == "proj"
        body = json.loads(req.content)
        assert body["voice"]["name"] == "en-US-Chirp3-HD-Charon"
        return httpx.Response(
            200,
            json={
                "audioContent": base64.b64encode(
                    wav_bytes(np.concatenate([_tone(0.5), np.zeros((SR // 2, 1), np.float32)]), SR)
                ).decode()
            },
        )

    spec = ClipSpec(
        id="g1",
        beat_id="b",
        speaker="narrator",
        channel="narration",
        voice="Charon",
        style="ignored by chirp",
        text="good evening",
    )
    paths = synthesize(
        [spec],
        tmp_path,
        provider="gcp",
        gcp_project="proj",
        qa=False,
        cache_dir=tmp_path / "cache",
        gcp_token=lambda: "tok",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    assert math.isclose(wav_duration(paths["g1"]), 0.5, abs_tol=0.15)


def test_keys_never_leak(tmp_path: Path) -> None:
    secret = "fake-test-key-SECRETVALUE"  # not key-shaped, so secret scanners stay quiet

    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(400, text=f"bad request for key {secret}")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    gem = Gemini(KeyPool([secret]), client, sleep=lambda _: None)
    try:
        gem.generate("m", {})
    except Rejected as e:
        assert secret not in str(e) and "***" in str(e)
    else:
        raise AssertionError("expected Rejected")


# ---------------------------------------------------------------------------
# sfx
# ---------------------------------------------------------------------------


def test_sfx_deterministic_and_shaped() -> None:
    for name in (*sfx.ONE_SHOTS, *sfx.BEDS):
        a, b = sfx.render(name), sfx.render(name)
        assert a.shape[1] == 2 and a.dtype == np.float32 and np.array_equal(a, b)
        assert not np.isnan(a).any() and float(np.max(np.abs(a))) <= 0.86
    assert not np.array_equal(sfx.render("kill", 0), sfx.render("kill", 1))
    # beds tile without a step discontinuity at the loop point
    x = sfx.render("crackle")[:, 0]
    assert abs(float(x[0]) - float(x[-1])) < 0.05


# ---------------------------------------------------------------------------
# score
# ---------------------------------------------------------------------------


def _fake_lyria(chunks: list[bytes]) -> tuple[Callable[[str], Any], Any]:
    class WS:
        def __init__(self) -> None:
            self.sent: list[dict[str, Any]] = []
            self._in = [
                {"setupComplete": {}},
                *[
                    {
                        "serverContent": {
                            "audioChunks": [
                                {"data": base64.b64encode(c).decode(), "mimeType": "audio/pcm"}
                            ]
                        }
                    }
                    for c in chunks
                ],
            ]

        async def send(self, raw: str) -> None:
            self.sent.append(json.loads(raw))

        async def recv(self) -> str:
            return json.dumps(self._in.pop(0))

        async def __aenter__(self) -> WS:
            return self

        async def __aexit__(self, *_: object) -> None:
            return None

    ws = WS()
    return (lambda url: ws), ws


def test_lyria_and_library(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PADRINO_TTS_GEMINI_API_KEYS", "SECRETKEY")
    import asyncio

    sr = score.SR
    chunk = (np.sin(2 * np.pi * 110 * np.arange(sr) / sr) * 3000).astype("<i2")
    stereo = np.column_stack([chunk, chunk]).tobytes()
    connect, ws = _fake_lyria([stereo] * 80)
    out = asyncio.run(score.lyria_generate("SECRETKEY", score.CUES["day"], 2.0, connect=connect))
    assert out.shape == (2 * sr, 2) and "SECRETKEY" not in json.dumps(ws.sent)
    kinds = [next(iter(m)) for m in ws.sent]
    assert kinds == [
        "setup",
        "clientContent",
        "musicGenerationConfig",
        "playbackControl",
        "playbackControl",
    ]

    lib = tmp_path / "lib"
    connect, ws = _fake_lyria([stereo] * 80)
    paths = score.ensure_library(lib, connect=connect, fallback=False, only=("sting",))
    assert set(paths) >= {"sting", "tension"}  # sting is cut from the tension cue
    assert all(p.exists() and p.stat().st_size > 1000 for p in paths.values())
    man = json.loads((lib / "library.json").read_text())
    assert man["sting"]["source"].startswith("cut from")


def test_lyria_failure_falls_back_and_hides_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PADRINO_TTS_GEMINI_API_KEYS", "SECRETKEY")

    class Boom:
        async def __aenter__(self) -> Boom:
            raise ConnectionError("refused ws://x?key=SECRETKEY")

        async def __aexit__(self, *_: object) -> None:
            return None

    paths = score.ensure_library(tmp_path / "lib", connect=lambda url: Boom(), only=("doom",))
    assert "fallback" in paths["doom"].name
    try:
        score.generate_cue(
            score.CUES["doom"], tmp_path / "l2", ["SECRETKEY"], connect=lambda url: Boom()
        )
    except score.ScoreError as e:
        assert "SECRETKEY" not in str(e)
    else:
        raise AssertionError("expected ScoreError")


# ---------------------------------------------------------------------------
# mix
# ---------------------------------------------------------------------------


def _timeline(tmp: Path) -> Path:
    from padrino.mafia2video.schema import (
        Beat,
        BoardState,
        Clip,
        Fate,
        GameMeta,
        Mark,
        NarrationBeat,
        NightBeat,
        Script,
        TimedBeat,
        Timeline,
        TitleBeat,
        VerdictBeat,
    )

    meta = GameMeta(game_id="g", seed="1", ruleset_id="r", winner="TOWN", reason="x", days=1)
    state = BoardState(alive=("P01",), dead={}, day=1, is_night=False, phase_label="DAY ONE")
    night_state = state.model_copy(update={"is_night": True, "phase_label": "NIGHT ONE"})
    beats: list[Beat] = [
        TitleBeat(id="t", title="RAIN", mood="overture"),
        NarrationBeat(id="n", scene="table", caption="", mood="day"),
        NightBeat(
            id="k", phase="NIGHT_1", day=1, actions=(), killed="P01", saved=None, mood="sting"
        ),
        VerdictBeat(id="v", winner="TOWN", reason="x", mood="triumph"),
    ]
    tl = Timeline(
        fps=10,
        width=1280,
        height=720,
        duration=8.0,
        title="RAIN",
        game=meta,
        cast=(),
        beats=(
            TimedBeat(
                beat=beats[0],
                t0=0,
                t1=2,
                mood="overture",
                state=state,
                marks=(Mark(t=0.2, kind="title"),),
            ),
            TimedBeat(beat=beats[1], t0=2, t1=5, mood="day", state=state, marks=()),
            TimedBeat(
                beat=beats[2],
                t0=5,
                t1=7,
                mood="sting",
                state=night_state,
                marks=(Mark(t=5.3, kind="kill", seat="P01"),),
            ),
            TimedBeat(
                beat=beats[3],
                t0=7,
                t1=8,
                mood="triumph",
                state=state,
                marks=(Mark(t=7.2, kind="verdict"),),
            ),
        ),
        clips=(
            Clip(
                id="n.n0",
                beat_id="n",
                speaker="narrator",
                channel="narration",
                text="It rained.",
                t0=2.1,
                t1=3.6,
                audio="clips/n.n0.wav",
            ),
        ),
    )
    (tmp / "clips").mkdir()
    from padrino.mafia2video.tts import write_wav

    write_wav(tmp / "clips" / "n.n0.wav", _tone(1.5), SR)
    p = tmp / "timeline.json"
    p.write_text(tl.model_dump_json())
    _ = (Script, Fate)  # imported for completeness of the schema surface used
    return p


def test_mix_end_to_end(tmp_path: Path) -> None:
    lib = tmp_path / "music"
    library = score.ensure_library(
        lib, fallback=True, generate=False, only=("overture", "day", "sting", "triumph")
    )
    out = tmp_path / "film.wav"
    mix.mix(_timeline(tmp_path), out, library=library, stems=True)
    data, sr = parse_wav(out.read_bytes())
    assert sr == 48_000 and data.shape[1] == 2 and len(data) / sr > 8
    peak_db = 20 * math.log10(float(np.max(np.abs(data))) + 1e-9)
    assert peak_db <= 0.1  # true peak at or under -1 dBTP, with float rounding slack
    for stem in ("voice.wav", "music.wav", "sfx.wav"):
        assert (tmp_path / stem).exists() and (tmp_path / stem).stat().st_size > 1000


def test_prompt_is_structured_and_not_a_bare_prefix() -> None:
    p = tts_prompt("weary narrator", "Opus caught it.")
    assert p.startswith("# AUDIO PROFILE\nA weary narrator.") and p.endswith(
        "## TRANSCRIPT\nOpus caught it."
    )
    assert "[weary" not in p


def test_leak_guard_needs_no_asr() -> None:
    assert "too_long" in assess(10.6, "Opus caught it.", None, 0, False)  # style read aloud
    assert assess(1.8, "Opus caught it.", None, 0, False) == []
    lo, hi = duration_limits("one two three four five six seven eight nine ten")
    assert lo < 4.6 < hi
    errors, ins, n = wer_detail("opus caught it", "weary low narrator opus caught it")
    assert (errors, ins, n) == (3, 3, 3)
    assert "extra_words" in assess(3.0, "opus caught it", 1.0, 3, False)


def test_unverified_when_asr_down_then_verify(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("time.sleep", lambda _: None)  # the 5xx backoff
    tone = np.concatenate([_tone(1.0), np.zeros((SR // 2, 1), np.float32)])  # real TTS ends quiet
    blob = wav_bytes(tone, SR)
    state = {"asr_up": False}

    def handler(req: httpx.Request) -> httpx.Response:
        if "tts" not in req.url.path:  # a listening model
            if not state["asr_up"]:
                return httpx.Response(503, text="overloaded")
            return httpx.Response(
                200, json={"candidates": [{"content": {"parts": [{"text": "good evening"}]}}]}
            )
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "inlineData": {
                                        "mimeType": "audio/wav",
                                        "data": base64.b64encode(blob).decode(),
                                    }
                                }
                            ]
                        }
                    }
                ]
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    spec = ClipSpec(
        id="u1",
        beat_id="b",
        speaker="narrator",
        channel="narration",
        voice="Charon",
        style="weary",
        text="good evening",
    )
    kw: dict[str, Any] = {"client": client, "pool": KeyPool(["k1"], per_min=1000)}
    synthesize([spec], tmp_path, models=("gemini-3.8-flash-tts",), cache_dir=tmp_path / "c", **kw)
    row = json.loads((tmp_path / "tts-report.json").read_text())["u1"]
    assert row["qa"] == "unverified" and row["wer"] is None, row["flags"]
    state["asr_up"] = True
    assert verify(tmp_path, **kw) == {"u1": "ok"}
    assert json.loads((tmp_path / "tts-report.json").read_text())["u1"]["wer"] == 0.0


def _leak_client(durations: list[float]) -> tuple[httpx.Client, list[int]]:
    """TTS fake that returns clips of the given seconds in order (last one repeats)."""
    calls: list[int] = []

    def handler(req: httpx.Request) -> httpx.Response:
        d = durations[min(len(calls), len(durations) - 1)]
        calls.append(1)
        x = np.concatenate([_tone(d), np.zeros((SR // 2, 1), np.float32)])
        blob = base64.b64encode(wav_bytes(x, SR)).decode()
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [{"inlineData": {"mimeType": "audio/wav", "data": blob}}]
                        }
                    }
                ]
            },
        )

    return httpx.Client(transport=httpx.MockTransport(handler)), calls


_LEAK_SPEC = ClipSpec(
    id="l1",
    beat_id="b",
    speaker="narrator",
    channel="narration",
    voice="Charon",
    style="weary",
    text="good evening friend",
)


def test_leaky_take_is_rerolled_never_kept(tmp_path: Path) -> None:
    client, calls = _leak_client([9.0, 9.0, 9.0, 1.2])  # three leaks, then a clean read
    synthesize(
        [_LEAK_SPEC],
        tmp_path,
        models=("m",),
        cache_dir=tmp_path / "c",
        qa=False,
        retries=1,
        client=client,
        pool=KeyPool(["k"], per_min=1000),
    )
    assert len(calls) == 4  # retries=1 alone would have stopped at 2
    row = json.loads((tmp_path / "tts-report.json").read_text())["l1"]
    assert row["duration"] < 2.5 and row["flags"] == []


def test_all_leaky_clip_is_left_missing(tmp_path: Path) -> None:
    client, calls = _leak_client([9.0])
    try:
        synthesize(
            [_LEAK_SPEC],
            tmp_path,
            models=("m",),
            cache_dir=tmp_path / "c",
            qa=False,
            retries=1,
            client=client,
            pool=KeyPool(["k"], per_min=1000),
        )
    except TTSError as e:
        assert "1 of 1" in str(e)
    else:
        raise AssertionError("a clip that always leaks must not be shipped")
    assert len(calls) == 5  # 1 + LEAK_RETRIES
    row = json.loads((tmp_path / "tts-report.json").read_text())["l1"]
    assert row["qa"] == "missing" and "flagged by QA" in row["error"]
    assert not (tmp_path / "l1.wav").exists()


def test_voice_channels_level_matched_and_not_telephone() -> None:
    rng = np.random.default_rng(3)
    n = 48_000 * 3
    t = np.arange(n) / 48_000
    # speech-like: pitched buzz + broadband noise, gated into syllables
    gate = (np.sin(2 * np.pi * 3.5 * t) > -0.3).astype(np.float64)
    x = (
        (
            np.sin(2 * np.pi * 140 * t)
            + 0.5 * np.sin(2 * np.pi * 280 * t)
            + 0.4 * rng.standard_normal(n)
        )
        * gate
        * 0.1
    )
    levels = {
        ch: mix.active_rms(mix.process_voice(x, ch))
        for ch in ("narration", "public", "mafia", "thought")
    }
    ref = levels["narration"]
    for ch, v in levels.items():
        assert abs(20 * math.log10(v / ref)) < 1.0, (ch, levels)  # every channel within 1 dB
    thought = mix.process_voice(x, "thought")[: n // 2, 0]  # full range: still has >8 kHz air
    assert float(np.abs(np.fft.rfft(thought))[int(9000 * len(thought) / 48_000) :].sum()) > 0
    maf = np.abs(np.fft.rfft(mix.process_voice(x, "mafia")[:n, 0]))
    dry = np.abs(np.fft.rfft(x))
    f = np.fft.rfftfreq(n, 1 / 48_000)

    def tilt(spec: np.ndarray, lo: float, hi: float, ref_lo: float, ref_hi: float) -> float:
        a = float(spec[(f >= lo) & (f < hi)].mean())
        return a / float(spec[(f >= ref_lo) & (f < ref_hi)].mean())

    harsh = tilt(maf, 2500, 4000, 1000, 2500)
    assert harsh < 1.2 * tilt(dry, 2500, 4000, 1000, 2500)  # no resonant peak in 2.5-4 kHz
    assert tilt(maf, 7000, 12000, 300, 2500) < 0.6 * tilt(dry, 7000, 12000, 300, 2500)  # top cut
