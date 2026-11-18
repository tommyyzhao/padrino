"""End-to-end: game DB -> narrated noir documentary MP4.

Every step writes into ``work_dir`` and is skipped when its output exists, so a
hand-edited ``script.json`` re-renders without re-running the director, and
synthesized voices and generated music are reused across runs and films.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import subprocess
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from padrino.llm.secrets import resolve_secret
from padrino.mafia2video.cast import build_cast, load_registry
from padrino.mafia2video.director import DEFAULT_DIRECTOR_MODEL, direct, gateway_complete
from padrino.mafia2video.names import reporting_names_for
from padrino.mafia2video.preflight import preflight
from padrino.mafia2video.schema import Script
from padrino.mafia2video.source import GameRecord, load_game
from padrino.mafia2video.timeline import layout, plan_clips

DEFAULT_CHECKER_MODEL = "cx/gpt-6-luna"
DEFAULT_MUSIC_DIR = Path("~/.cache/padrino/mafia2video/music").expanduser()


def _log(msg: str) -> None:
    print(f"[mafia2video {datetime.now(UTC):%H:%M:%S}] {msg}", file=sys.stderr, flush=True)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _git_head() -> str:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
            cwd=Path(__file__).parent,
        )
        return out.stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def mux(video: Path, audio: Path, out: Path) -> Path:
    """Delivery encode: film-grain tuned H.264 at ~10 Mbps (grain is incompressible at CRF)."""
    subprocess.run(
        [
            "ffmpeg", "-v", "error", "-y", "-i", str(video), "-i", str(audio),
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "libx264", "-preset", "slow", "-tune", "grain", "-b:v", "10M",
            "-maxrate", "14M", "-bufsize", "20M", "-pix_fmt", "yuv420p",
            "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
            "-c:a", "aac", "-b:a", "256k", "-movflags", "+faststart", "-shortest", str(out),
        ],
        check=True,
    )  # fmt: skip
    return out


async def make_script(
    record: GameRecord,
    work: Path,
    *,
    director_model: str,
    checker_model: str | None,
    base_url: str,
    key_ref: str,
    notes: str,
    polish: bool = True,
) -> Script:
    path = work / "script.json"
    if path.exists():
        _log(f"script: reusing {path} (delete it to re-direct)")
        return Script.model_validate_json(path.read_text("utf-8"))
    cast = build_cast(record, reporting_names=reporting_names_for(record))
    if not polish:
        _log("director: off (deterministic plan, templated narration)")
        script, transcript = await direct(record, cast, None)
        path.write_text(script.model_dump_json(indent=1), "utf-8")
        return script
    key = resolve_secret(key_ref)
    complete = gateway_complete(director_model, base_url=base_url, api_key=key)
    checker = (
        gateway_complete(checker_model, base_url=base_url, api_key=key) if checker_model else None
    )
    if checker is None:
        _log("WARNING: fact-check is OFF; narration is unverified")
    _log(f"director: {director_model} (fact-check: {checker_model or 'off'})")
    script, transcript = await direct(
        record, cast, complete, checker=checker, notes=notes, log=_log
    )
    (work / "director").mkdir(exist_ok=True)
    stamp = f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}"
    (work / "director" / f"transcript-{stamp}.json").write_text(json.dumps(transcript, indent=1))
    path.write_text(script.model_dump_json(indent=1), "utf-8")
    return script


async def make_film(
    *,
    db_url: str,
    game: str,
    work_dir: Path,
    out: Path | None = None,
    director_model: str = DEFAULT_DIRECTOR_MODEL,
    checker_model: str | None = DEFAULT_CHECKER_MODEL,
    base_url: str = "http://127.0.0.1:4000/v1",
    key_ref: str = "env:PADRINO_GATEWAY_API_KEY",
    tts_key_ref: str = "env:PADRINO_TTS_GEMINI_API_KEYS",
    tts_models: tuple[str, ...] | None = None,
    polish: bool = True,
    allow_unverified: bool = False,
    notes: str = "",
    music_dir: Path = DEFAULT_MUSIC_DIR,
    workers: int = 5,
    scale: float = 1.0,
    stop_after: str | None = None,
    log: Callable[[str], None] = _log,
) -> Path:
    """Run every step; ``stop_after`` in {script, timeline, audio} ends early."""
    from padrino.mafia2video import mix as mixer
    from padrino.mafia2video import render, tts

    work = work_dir.expanduser().resolve()
    work.mkdir(parents=True, exist_ok=True)
    t_start = time.time()
    timings: dict[str, float] = {}

    def step(name: str, t0: float) -> None:
        timings[name] = round(time.time() - t0, 1)
        log(f"{name}: {timings[name]}s")

    t0 = time.time()
    game_json = work / "game.json"
    if game_json.exists():
        record = GameRecord.model_validate_json(game_json.read_text("utf-8"))
    else:
        record = await load_game(db_url, game, source_label=Path(db_url.split("///")[-1]).name)
        game_json.write_text(record.model_dump_json(indent=1), "utf-8")
    step("source", t0)

    t0 = time.time()
    script = await make_script(
        record,
        work,
        director_model=director_model,
        checker_model=checker_model,
        base_url=base_url,
        key_ref=key_ref,
        notes=notes,
        polish=polish,
    )
    step("script", t0)
    if stop_after == "script":
        return work / "script.json"

    t0 = time.time()
    reg = load_registry()
    specs = plan_clips(
        script,
        narrator_voice=reg["narrator"]["voice"],
        narrator_style=reg["narrator"]["style"],
    )
    tts_model = (tts_models or (tts.DEFAULT_MODEL,))[0]  # exactly one model per film
    preflight(script, record, tts_model=tts_model)  # free checks first: nothing paid yet
    clips = tts.synthesize(specs, work / "clips", key_ref=tts_key_ref, models=(tts_model,))
    tts.assert_shippable(work / "clips", allow_unverified=allow_unverified)
    timeline = layout(
        script,
        specs,
        {k: tts.wav_duration(p) for k, p in clips.items()},
        {k: tts.envelope(p, 30) for k, p in clips.items()},
    )
    tl_path = work / "timeline.json"
    tl_path.write_text(timeline.model_dump_json(indent=1), "utf-8")
    step("voices+timeline", t0)
    log(f"timeline: {timeline.duration / 60:.2f} min, {len(timeline.clips)} clips")
    if stop_after == "timeline":
        return tl_path

    t0 = time.time()
    audio = mixer.mix(tl_path, work / "audio.wav", music_dir=music_dir)
    step("mix", t0)
    if stop_after == "audio":
        return audio

    t0 = time.time()
    video = render.render_video(tl_path, work / "video.mp4", workers=workers, scale=scale)
    step("render", t0)

    final = out or work / f"{record.meta.seed}.mp4"
    mux(video, audio, final)
    timings["total"] = round(time.time() - t_start, 1)
    manifest: dict[str, Any] = {
        "film": str(final),
        "sha256": _sha(final),
        "game": record.meta.model_dump(),
        "title": script.title,
        "duration_s": timeline.duration,
        "director_model": director_model,
        "tts_model": tts_model,
        "checker_model": checker_model,
        "git_head": _git_head(),
        "created_at": datetime.now(UTC).isoformat(),
        "host": platform.platform(),
        "python": platform.python_version(),
        "timings_s": timings,
        "inputs": {
            "script.json": _sha(work / "script.json"),
            "timeline.json": _sha(tl_path),
            "audio.wav": _sha(audio),
        },
        "env": {"workers": workers, "scale": scale, "PADRINO_DB": os.path.basename(db_url)},
    }
    (work / "manifest.json").write_text(json.dumps(manifest, indent=1), "utf-8")
    log(f"done: {final} ({timings['total']}s)")
    return final
