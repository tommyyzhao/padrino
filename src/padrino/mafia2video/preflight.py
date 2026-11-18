"""Free checks that run before any paid step (TTS, music, render)."""

from __future__ import annotations

from importlib import resources

from padrino.mafia2video.schema import Script
from padrino.mafia2video.source import GameRecord
from padrino.mafia2video.validate import validate_script


class PreflightError(RuntimeError):
    pass


def preflight(
    script: Script, record: GameRecord, *, tts_model: str, min_thoughts: int = 20
) -> None:
    """Raise ``PreflightError`` listing everything wrong: policy, logos, voices, model."""
    problems = validate_script(script, record, min_thoughts=min_thoughts)
    logos = resources.files("padrino.mafia2video") / "assets" / "logos"
    for c in script.cast:
        if not c.logo or not (logos / c.logo).is_file():
            problems.append(f"{c.seat}: logo {c.logo!r} missing from assets/logos")
        if not c.voice:
            problems.append(f"{c.seat}: no voice")
    voices = [c.voice for c in script.cast]
    if len(set(voices)) != len(voices):
        problems.append("two seats share a voice")
    if not tts_model:
        problems.append("no TTS model chosen")
    if problems:
        raise PreflightError("; ".join(problems[:12]))
