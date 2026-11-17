from __future__ import annotations

from pathlib import Path

import pytest

from padrino.mafia2video.render import have_chromium, render_stills
from padrino.mafia2video.schema import Timeline

FIXTURE = Path(__file__).parent / "fixtures" / "timeline-mini.json"

needs_chromium = pytest.mark.skipif(
    not have_chromium(), reason="playwright chromium/ffmpeg missing"
)


def test_fixture_validates() -> None:
    tl = Timeline.model_validate_json(FIXTURE.read_text())
    assert {b.beat.kind for b in tl.beats} >= {
        "title", "cast", "phase", "line", "vote", "night", "reveal", "narration", "verdict", "outro",
    }  # fmt: skip
    assert len(tl.cast) == 7


@needs_chromium
def test_stills_render_and_are_deterministic(tmp_path: Path) -> None:
    times = [8.0, 50.0]
    a = render_stills(FIXTURE, times, tmp_path / "a", scale=0.25)
    # same times, reversed order, fresh browser: seeking order must not matter
    b = render_stills(FIXTURE, times[::-1], tmp_path / "b", scale=0.25)
    assert len(a) == 2
    assert all(p.read_bytes().startswith(b"\x89PNG") for p in a)
    by_name = {p.name: p.read_bytes() for p in b}
    for p in a:
        assert by_name[p.name] == p.read_bytes()
