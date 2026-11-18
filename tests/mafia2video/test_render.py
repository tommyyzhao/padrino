from __future__ import annotations

import json
from pathlib import Path

import pytest

from padrino.mafia2video.render import audit_frames, have_chromium, render_stills, render_video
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


V2_FIXTURE = Path(__file__).parent / "fixtures" / "timeline-v2.json"
_VIDEO = Path.home() / "Documents/private-blog-memory/padrino-blog/video/v2-design"
# real timelines produced by film-director; they live outside the repo, so tests that use them skip when absent
PLAN = _VIDEO / "plan-x300" / "timeline.json"
V2_GAME = _VIDEO / "v2-fixture" / "timeline.json"
needs_real = pytest.mark.skipif(
    not (PLAN.exists() and V2_GAME.exists()), reason="film-director timelines not on disk"
)


@needs_chromium
def test_v2_scenes_render_deterministically(tmp_path: Path) -> None:
    """mafia_chat, nomination, defense, trial, flip and credits-only outro, in two seek orders."""
    times = [18.0, 24.0, 33.0, 42.0, 50.0, 64.0, 84.0, 105.0]
    a = render_stills(V2_FIXTURE, times, tmp_path / "a", scale=0.25)
    b = render_stills(V2_FIXTURE, times[::-1], tmp_path / "b", scale=0.25)
    assert {p.name: p.read_bytes() for p in a} == {p.name: p.read_bytes() for p in b}
    assert len({p.read_bytes() for p in a}) == len(times)  # every scene actually draws something


@needs_chromium
def test_parallel_video_is_byte_identical(tmp_path: Path) -> None:
    kw = {"workers": 2, "scale": 0.25, "t_start": 30.0, "t_end": 31.0}
    a = render_video(V2_FIXTURE, tmp_path / "a.mp4", **kw)  # type: ignore[arg-type]
    b = render_video(V2_FIXTURE, tmp_path / "b.mp4", **kw)  # type: ignore[arg-type]
    assert a.read_bytes() == b.read_bytes()


@needs_chromium
def test_missing_logo_falls_back_to_monogram(tmp_path: Path) -> None:
    tl = json.loads(FIXTURE.read_text())
    tl["cast"][0]["logo"] = "no-such-logo.svg"
    tl["cast"][1]["logo"] = ""  # used to read the logo directory itself and crash
    tl["cast"][2]["logo"] = "../schema.py"  # must not escape the logo directory
    p = tmp_path / "tl.json"
    p.write_text(json.dumps(tl))
    (png,) = render_stills(p, [30.0], tmp_path / "out", scale=0.25)
    assert png.read_bytes().startswith(b"\x89PNG")


def _audit_times(path: Path, step: float = 1.0) -> list[float]:
    """Every `step` seconds, plus every 2nd frame of the first 19 frames of each beat (where transitions live)."""
    d = json.loads(path.read_text())
    ts = {round(i * step, 4) for i in range(int(d["duration"] / step))}
    for b in d["beats"][1:]:
        ts |= {
            round(b["t0"] + j / d["fps"], 4)
            for j in range(0, 19, 2)
            if b["t0"] + j / d["fps"] < d["duration"]
        }
    return sorted(ts)


def _overlap(a: dict[str, float], b: dict[str, float]) -> bool:
    return (
        min(a["x1"], b["x1"]) - max(a["x0"], b["x0"]) > 2
        and min(a["y1"], b["y1"]) - max(a["y0"], b["y0"]) > 2
    )


def _check_audit(path: Path, step: float = 1.0) -> None:
    """Name/role text on every visible card is >= 22px at 1080p and >= 4.5:1; stamps and
    placards never cover card text or the legend; transitions never leave text unreadable > 0.4s;
    a dead seat never speaks."""
    frames = audit_frames(path, _audit_times(path, step))
    assert not [e for f in frames for e in f["errors"]]
    tags = [(f["t"], t) for f in frames for t in f["tags"]]
    assert tags
    for t, g in tags:
        assert g["namePx"] >= 22 and g["rolePx"] >= 22, (t, g)
        assert g["nameCR"] >= 4.5 and g["roleCR"] >= 4.5, (t, g)
    for f in frames:
        by: dict[str, list[dict[str, float]]] = {}
        for b in f["boxes"]:
            by.setdefault(b["name"], []).append(b)
        for s in by.get("stamp", []):
            assert not any(_overlap(s, x) for x in by.get("cardtext", []) + by.get("legend", [])), (
                f["t"]
            )
        for s in by.get("overlay", []):
            hits = by.get("cardtext", []) + by.get("tagtext", []) + by.get("legend", [])
            assert not any(_overlap(s, x) for x in hits), f["t"]
        for s in by.get("subtitle", []):
            hits = (
                by.get("cardtext", [])
                + by.get("tagtext", [])
                + by.get("legend", [])
                + by.get("overlay", [])
            )
            assert not any(_overlap(s, x) for x in hits), f["t"]
    fps = json.loads(path.read_text())["fps"]
    ordered = sorted(frames, key=lambda f: f["t"])
    run, longest = 0.0, 0.0
    for prev, f in zip([None, *ordered], ordered, strict=False):
        bad = bool(f["trans"] and f["trans"]["unreadable"])
        # a sampled frame stands for the gap to the previous sample, capped at 2 frames
        gap = 2 / fps if prev is None else min(f["t"] - prev["t"], 2 / fps)
        run = run + gap if bad else 0.0
        longest = max(longest, run)
    assert longest <= 0.4, longest


@needs_chromium
@pytest.mark.parametrize("path", [FIXTURE, V2_FIXTURE], ids=["mini", "v2-synthetic"])
def test_legibility_audit(path: Path) -> None:
    """Name/role text on every visible card is >= 22px at 1080p and >= 4.5:1; stamps and
    placards never cover card text or the legend; transitions never leave text unreadable > 0.4s;
    a dead seat never speaks."""
    _check_audit(path)


@needs_chromium
@needs_real
@pytest.mark.parametrize("path", [PLAN, V2_GAME], ids=["plan-x300", "v2-rules-game"])
def test_legibility_audit_real_timelines(path: Path) -> None:
    """Same audit on the real director output: 29-minute plan (sampled every 30 s) and the v2 rules game."""
    _check_audit(path, step=30.0 if path == PLAN else 6.0)


def _reveal_plaques(path: Path) -> dict[str, set[str]]:
    """Plaque texts shown on each reveal beat, sampled from 0.9 s in (plaque faded in) to the end of the beat."""
    d = json.loads(path.read_text())
    times, owner = [], {}
    for b in d["beats"]:
        if b["beat"]["kind"] != "reveal":
            continue
        t = b["t0"] + 0.9
        while t < b["t1"] - 0.05:
            times.append(round(t, 3))
            owner[round(t, 3)] = b["beat"]["id"]
            t += 0.4
    out: dict[str, set[str]] = {}
    for f in audit_frames(path, times):
        out.setdefault(owner[round(f["t"], 3)], set()).update(f["plaques"])
    return out


@needs_chromium
@needs_real
@pytest.mark.parametrize("path", [FIXTURE, PLAN], ids=["mini7_v1-mini", "mini7_v1-b004-plan"])
def test_v1_reveal_never_claims_the_table_learned(path: Path) -> None:
    """Honesty: where the table does not learn the role (v1), no frame of a reveal beat may say it does."""
    assert json.loads(path.read_text())["game"]["ruleset_id"] == "mini7_v1"
    plaques = _reveal_plaques(path)
    assert plaques
    for beat_id, texts in plaques.items():
        assert texts, beat_id
        assert not any("TABLE LEARNS" in t and "NEVER" not in t for t in texts), (beat_id, texts)
        assert any("NEVER LEARNS" in t for t in texts), (beat_id, texts)


@needs_chromium
def test_v2_reveal_shows_the_table_catching_up() -> None:
    """Under role_revealed=True the plaque must go from 'only you knew' to 'THE TABLE LEARNS' within the beat."""
    d = json.loads(V2_FIXTURE.read_text())
    assert d["game"]["ruleset_id"] == "mini7_v2"
    assert all(b["beat"]["role_revealed"] for b in d["beats"] if b["beat"]["kind"] == "reveal")
    texts = set().union(*_reveal_plaques(V2_FIXTURE).values())
    assert any("ONLY YOU KNEW" in t for t in texts)
    assert any(t.startswith("THE TABLE LEARNS") for t in texts)


def _single_last_reveal(tmp_path: Path) -> Path:
    """v2 fixture cut right after its first reveal, with no `revealed` state anywhere: the reveal is the
    LAST beat, so only the beat's own role_revealed can say the table learned."""
    d = json.loads(V2_FIXTURE.read_text())
    cut = next(i for i, b in enumerate(d["beats"]) if b["beat"]["kind"] == "reveal")
    d["beats"] = d["beats"][: cut + 1]
    keep = {b["beat"]["id"] for b in d["beats"]}
    d["clips"] = [c for c in d["clips"] if c["beat_id"] in keep]
    d["duration"] = d["beats"][-1]["t1"]
    for b in d["beats"]:
        b["state"]["revealed"] = []
    assert d["beats"][-1]["beat"]["role_revealed"] is True
    p = tmp_path / "single-last-reveal.json"
    p.write_text(json.dumps(d))
    return p


@needs_chromium
def test_table_learns_is_per_beat_not_per_film(tmp_path: Path) -> None:
    """A v2 game whose only reveal is the final beat (no later beat carries `revealed`) still shows
    'THE TABLE LEARNS'; flipping that beat's role_revealed to False must remove it."""
    p = _single_last_reveal(tmp_path)
    texts = set().union(*_reveal_plaques(p).values())
    assert any(t.startswith("THE TABLE LEARNS") for t in texts), texts
    d = json.loads(p.read_text())
    d["beats"][-1]["beat"]["role_revealed"] = False
    q = tmp_path / "single-last-reveal-v1.json"
    q.write_text(json.dumps(d))
    texts = set().union(*_reveal_plaques(q).values())
    assert texts and not any(t.startswith("THE TABLE LEARNS") for t in texts), texts
    assert any("NEVER LEARNS" in t for t in texts), texts
