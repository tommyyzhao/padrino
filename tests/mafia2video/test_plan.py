"""Deterministic plan, validation policy, schema, fail-closed fact-check and fixtures (no network)."""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any

import pytest

from padrino.mafia2video.cast import CastError, build_cast
from padrino.mafia2video.director import (
    FactCheckError,
    apply_polish,
    direct,
    factcheck,
    parse_factcheck,
)
from padrino.mafia2video.plan import PlanConfig, build_plan, pick_cold_open, spoken_words
from padrino.mafia2video.preflight import PreflightError, preflight
from padrino.mafia2video.schema import (
    CastBeat,
    ClipSpec,
    LineBeat,
    MafiaChatBeat,
    NightBeat,
    NominationBeat,
    OutroBeat,
    PhaseBeat,
    RevealBeat,
    Script,
    Timeline,
    TrialBeat,
    VerdictBeat,
)
from padrino.mafia2video.skeleton import build_skeleton
from padrino.mafia2video.source import GameRecord
from padrino.mafia2video.textutil import check_excerpt, chunk_message, sentence_spans
from padrino.mafia2video.timeline import estimate_durations, layout, plan_clips, speakable
from padrino.mafia2video.validate import narration_seconds, validate_script
from tests.mafia2video import games

NAMES = {
    "cc/claude-sonnet-5-5": "Halcyon Array",
    "cc/claude-haiku-5-5": "Vanta Meridian",
    "cc/claude-opus-5-5": "Quartz Lantern",
    "minimax/MiniMax-M3.1-Flash": "Nimbus Forge",
    "muse/muse-spark-1.3-contributor": "Obsidian Tide",
    "gcli/grok-4.7": "Helix Tundra",
    "cx/gpt-6-luna": "Cobalt Sunder",
}
RECORDS = {"mafia_win": games.mafia_win, "day1_mafia_lynch": games.day1_mafia_lynch}


def _plan(name: str, **cfg: Any) -> tuple[Script, GameRecord]:
    rec = RECORDS[name]()
    cast = build_cast(rec, reporting_names=NAMES)
    return build_plan(rec, cast, PlanConfig(**cfg)), rec


@pytest.mark.parametrize("name", list(RECORDS))
def test_plan_is_valid_deterministic_and_covers_everything(name: str) -> None:
    script, rec = _plan(name, max_thoughts=8)
    assert validate_script(script, rec, min_thoughts=8) == []
    again, _ = _plan(name, max_thoughts=8)
    assert script.model_dump_json() == again.model_dump_json()
    pub = {b.seq for b in script.beats if isinstance(b, LineBeat) and b.channel == "public"}
    src = {e.seq for e in rec.events if e.type == "PublicMessageSubmitted"}
    assert src <= pub  # every public message is voiced
    chat = [b for b in script.beats if isinstance(b, MafiaChatBeat)]
    assert chat[0].phase == "NIGHT_0_MAFIA_INTRO" and len(chat[0].messages) == 2  # Night 0 too
    assert sum(len(b.messages) for b in chat) == sum(
        1 for e in rec.events if e.type == "PrivateMessageSubmitted"
    )
    assert not any(isinstance(b, PhaseBeat) for b in script.beats)


def test_every_excerpt_is_a_clean_verbatim_slice() -> None:
    script, rec = _plan("mafia_win")
    for b in script.beats:
        if isinstance(b, LineBeat) and b.channel == "public":
            assert check_excerpt(rec.text_of(b.seq or -1) or "", b.text) is None


def test_chat_comes_before_that_nights_marks_and_lines_keep_log_order() -> None:
    script, _ = _plan("mafia_win")
    ids = [b.id for b in script.beats]
    assert ids.index("mafia-night_1") < ids.index("night-night_1")
    seqs = [b.seq for b in script.beats if isinstance(b, LineBeat) and b.seq is not None]
    cold = 1 if script.beats[0].id.startswith("cold-") else 0
    assert seqs[cold:] == sorted(seqs[cold:])


def test_narration_policy_is_enforced_in_code_not_prompt() -> None:
    script, rec = _plan("mafia_win")
    assert narration_seconds(script) <= 60 and not any(
        b.narration for b in script.beats if isinstance(b, CastBeat) and b.intros
    )
    # a phase/vote/reveal preface, a cast intro and a tableau are all rejected
    chatty = script.model_copy(
        update={
            "beats": tuple(
                b.model_copy(update={"narration": ("Day one begins in a cold city.",)})
                if b.kind in ("vote", "reveal", "line", "mafia_chat")
                else (
                    b.model_copy(update={"intros": ("Opus, seat three. The detective.",)})
                    if isinstance(b, CastBeat)
                    else b
                )
                for b in script.beats
            )
        }
    )
    errs = validate_script(chatty, rec)
    assert any("may not carry narration" in e or "vote narration" in e for e in errs)
    assert any("cast intros" in e for e in errs)
    wordy = script.model_copy(
        update={
            "beats": tuple(
                b.model_copy(update={"narration": ("word " * 30,) * 4})
                if b.kind == "verdict"
                else b
                for b in script.beats
            )
        }
    )
    assert any("limit" in e for e in validate_script(wordy, rec))


def test_verbatim_floor_rejects_dropped_messages_fragments_and_bad_order() -> None:
    script, rec = _plan("mafia_win")
    beats = list(script.beats)
    victim = next(
        i
        for i, b in enumerate(beats)
        if isinstance(b, LineBeat) and b.channel == "public" and not b.id.startswith("cold")
    )
    target = beats[victim]
    assert isinstance(target, LineBeat)
    dropped = script.model_copy(update={"beats": tuple(beats[:victim] + beats[victim + 1 :])})
    assert any("is not voiced" in e for e in validate_script(dropped, rec))
    src = rec.text_of(target.seq or -1)
    frag = target.model_copy(update={"text": "dodged every direct question so far"})
    bad = script.model_copy(update={"beats": (*beats[:victim], frag, *beats[victim + 1 :])})
    assert any("boundar" in e or "fragment" in e for e in validate_script(bad, rec))
    assert check_excerpt(src or "", "does not read as a real investigator") is not None
    beats[victim], beats[victim + 1] = beats[victim + 1], beats[victim]
    swapped = script.model_copy(update={"beats": tuple(beats)})
    assert any("log order" in e for e in validate_script(swapped, rec))


def test_thoughts_are_many_labelled_slices_of_the_models_own_notes() -> None:
    script, rec = _plan("mafia_win", max_thoughts=8)
    th = [b for b in script.beats if isinstance(b, LineBeat) and b.channel == "thought"]
    assert len(th) == 8
    assert all(b.text in (rec.thought(b.seat, b.phase) or "") for b in th)
    forged = script.model_copy(
        update={
            "beats": tuple(
                b.model_copy(update={"text": "I secretly planned it all."}) if b is th[0] else b
                for b in script.beats
            )
        }
    )
    assert any("not a verbatim slice" in e for e in validate_script(forged, rec, min_thoughts=8))


def test_outro_is_credits_only() -> None:
    script, rec = _plan("mafia_win")
    out = script.beats[-1]
    assert isinstance(out, OutroBeat) and out.facts == () and out.credits
    assert any(
        "credits only" in e
        for e in validate_script(
            script.model_copy(
                update={
                    "beats": (
                        *script.beats[:-1],
                        out.model_copy(update={"facts": ("94 messages",)}),
                    )
                }
            ),
            rec,
        )
    )


def test_cold_open_never_spoils() -> None:
    script, rec = _plan("mafia_win")
    cast = script.cast
    pick = pick_cold_open(rec, cast)
    if pick is not None:
        ev = next(e for e in rec.events if e.seq == pick[0])
        assert ev.phase.startswith("DAY_1") and ev.actor in {c.seat for c in cast if c.fate is None}
    first = script.beats[0]
    assert first.kind in ("title", "line")


def test_reporting_names_speak_but_screen_text_stays_verbatim() -> None:
    script, _ = _plan("mafia_win")
    specs = plan_clips(script, narrator_voice="Charon", narrator_style="noir")
    assert not any(re.search(r"\bP0\d\b", s.text) for s in specs)
    line = next(b for b in script.beats if isinstance(b, LineBeat) and "P0" in b.text)
    assert "P0" in line.text  # on-screen text keeps the log's ids
    names = {c.seat: c.name for c in script.cast}
    assert speakable("P04 voted P06 on R2", names) == "Nimbus Forge voted Helix Tundra on round 2"
    assert script.cast[0].name == "Halcyon Array"


def test_timeline_marks_votes_with_direction_and_abstains_and_revealed_set() -> None:
    rec = games.mafia_win("mini7_v2")
    cast = build_cast(rec, reporting_names=NAMES)
    script = build_plan(rec, cast, PlanConfig(max_thoughts=4))
    specs = plan_clips(script, narrator_voice="Charon", narrator_style="noir")
    tl = layout(script, specs, estimate_durations(specs))
    Timeline.model_validate_json(tl.model_dump_json())
    votes = [m for b in tl.beats for m in b.marks if m.kind == "vote"]
    assert votes and all(m.seat and m.target for m in votes)
    p1, p2 = (b for b in tl.beats if b.beat.kind == "vote")
    assert "P04" in p2.state.revealed and p1.state.revealed == ()
    v1 = games.mafia_win("mini7_v1")
    tl1 = layout(*_lay(v1))
    assert all(b.state.revealed == () for b in tl1.beats)  # mini7_v1: the table never learns
    assert isinstance(tl1.beats[-1].beat, OutroBeat) and tl1.beats[-1].beat.facts == ()
    chat = next(b for b in tl.beats if b.beat.kind == "mafia_chat")
    assert chat.state.is_night and chat.state.phase_label == "NIGHT ZERO"
    clips = [c for c in tl.clips if c.beat_id == chat.beat.id]
    assert [c.channel for c in clips] == ["mafia", "mafia"] and chat.t0 < clips[0].t0


def _lay(rec: GameRecord) -> tuple[Script, list[ClipSpec], dict[str, float]]:
    cast = build_cast(rec, reporting_names=NAMES)
    script = build_plan(rec, cast, PlanConfig(max_thoughts=4))
    specs = plan_clips(script, narrator_voice="Charon", narrator_style="noir")
    return script, specs, estimate_durations(specs)


def test_abstain_split_night_dead_detective_and_mafia_win_skeleton() -> None:
    rec = games.mafia_win()
    cast = build_cast(rec)
    beats = build_skeleton(rec, cast)
    kinds = [b.kind for b in beats]
    assert kinds[:2] == ["title", "cast"] and "phase" not in kinds
    assert [b.seat for b in beats if isinstance(b, RevealBeat)] == [
        "P04",
        "P05",
        "P03",
        "P01",
    ]  # last kill has its beat
    verdict = beats[-2]
    assert isinstance(verdict, VerdictBeat) and verdict.winner == "MAFIA"
    night1 = next(b for b in beats if isinstance(b, NightBeat) and b.phase == "NIGHT_1")
    assert night1.killed == "P05" and night1.findings[0].finding == "MAFIA"
    night2 = next(b for b in beats if isinstance(b, NightBeat) and b.phase == "NIGHT_2")
    assert [a.action for a in night2.actions] == [
        "protect",
        "kill",
        "kill",
    ]  # Detective dead: no probe
    script = build_plan(rec, cast)
    specs = plan_clips(script, narrator_voice="C", narrator_style="n")
    tl = layout(script, specs, estimate_durations(specs))
    verdict_tb = next(b for b in tl.beats if b.beat.kind == "verdict")
    assert verdict_tb.mood == "doom"  # a Mafia win is not scored as a Town triumph


def test_day1_mafia_lynch_fixture() -> None:
    script, rec = _plan("day1_mafia_lynch")
    assert validate_script(script, rec, min_thoughts=0) == []
    rev = [b for b in script.beats if isinstance(b, RevealBeat)]
    assert rev[0].seat == "P06" and rev[0].faction == "MAFIA"
    cold = script.beats[0]
    if isinstance(cold, LineBeat):
        assert cold.seat != "P06"  # the first lynch victim is never in the teaser


def test_split_night_is_flagged_by_the_engine_facts() -> None:
    rec = games.mafia_win()
    events = list(rec.events)
    i = next(k for k, e in enumerate(events) if e.type == "NightResolved")
    kills = [k for k, e in enumerate(events[:i]) if e.type == "MafiaKillVoteSubmitted"][-2:]
    events[kills[1]] = events[kills[1]].model_copy(update={"payload": {"target": "P02"}})
    events[i] = events[i].model_copy(
        update={"payload": {**events[i].payload, "mafia_kill_target": None, "eliminated": None}}
    )
    events = [
        e
        for e in events
        if not (
            e.type == "PlayerEliminated"
            and e.payload.get("cause") == "night_kill"
            and e.seq == events[i].seq + 1
        )
    ]
    split = rec.model_copy(update={"events": tuple(events)})
    night = next(b for b in build_skeleton(split, build_cast(split)) if isinstance(b, NightBeat))
    assert night.split and night.killed is None


# -- fact-check fails closed -------------------------------------------------------------------


def test_factcheck_malformed_or_missing_reply_is_never_a_pass() -> None:
    for bad in (
        "",
        "sure, looks fine",
        "{not json",
        '{"issues": []}',
        '{"problems": "none"}',
        "[]",
        '{"problems": ["Seat P03 never voted"]}',
        '{"problems": [["x"]]}',
        '{"problems": [{"beat": "b", "why": "w"}]}',
        '{"problems": [{"beat": "b", "sentence": "s"}]}',
        '{"problems": [{"beat": "b", "sentence": "s", "why": "w"}, "stray"]}',
    ):
        with pytest.raises(FactCheckError):
            parse_factcheck(bad)
    assert parse_factcheck('{"problems": []}') == []
    assert (
        "fix it"
        in parse_factcheck('{"problems":[{"beat":"b","sentence":"s","why":"w","fix":"fix it"}]}')[0]
    )
    script, rec = _plan("mafia_win")

    async def junk(system: str, user: str) -> str:
        return "no idea"

    with pytest.raises(FactCheckError):
        asyncio.run(factcheck(rec, script, junk))


def test_direct_rejects_script_when_checker_is_unusable_and_runs_it_on_the_last_attempt() -> None:
    rec = games.mafia_win()
    cast = build_cast(rec, reporting_names=NAMES)
    base = build_plan(rec, cast, PlanConfig(max_thoughts=22, min_thoughts=5))
    nar = {b.id: list(b.narration) for b in base.beats if b.narration}
    reply = json.dumps({"title": "Test Noir", "subtitle": "s", "narration": nar})
    seen: list[int] = []

    async def complete(system: str, user: str) -> str:
        return reply

    async def junk(system: str, user: str) -> str:
        seen.append(1)
        return "lgtm"

    with pytest.raises(Exception, match="unverified"):
        asyncio.run(
            direct(
                rec, cast, complete, checker=junk, cfg=PlanConfig(max_thoughts=22, min_thoughts=5)
            )
        )
    assert len(seen) >= 6  # every attempt, the last one included, was checked (2 tries each)

    async def clean(system: str, user: str) -> str:
        return '{"problems": []}'

    script, transcript = asyncio.run(
        direct(rec, cast, complete, checker=clean, cfg=PlanConfig(max_thoughts=22, min_thoughts=5))
    )
    assert script.title == "Test Noir" and transcript[-1]["factcheck"] == []
    script2, _ = asyncio.run(
        direct(rec, cast, None, cfg=PlanConfig(max_thoughts=22, min_thoughts=5))
    )  # no LLM
    assert spoken_words(script2)["narration"] > 0


def test_apply_polish_cannot_add_narration_to_a_forbidden_beat() -> None:
    script, _ = _plan("mafia_win")
    _, errs = apply_polish(script, {"narration": {"vote-day_1": ["Day one ends."]}})
    assert any("may not carry narration" in e for e in errs)


# -- cast / preflight -------------------------------------------------------------------------


def test_unknown_model_fails_at_cast_time_and_missing_logo_fails_preflight() -> None:
    rec = games.mafia_win()
    odd = rec.model_copy(
        update={
            "seats": (
                rec.seats[0].model_copy(update={"model_slug": "zz/unknown-1"}),
                *rec.seats[1:],
            )
        }
    )
    with pytest.raises(CastError, match=r"no models\.yaml row"):
        build_cast(odd)
    cast = build_cast(rec)
    script = build_plan(rec, cast, PlanConfig(max_thoughts=22, min_thoughts=5))
    preflight(script, rec, tts_model="m", min_thoughts=5)
    broken = script.model_copy(
        update={"cast": (script.cast[0].model_copy(update={"logo": "nope.svg"}), *script.cast[1:])}
    )
    with pytest.raises(PreflightError, match=r"nope\.svg"):
        preflight(broken, rec, tts_model="m", min_thoughts=5)


def test_text_helpers() -> None:
    t = "Hi all, P01 here. This is a real argument about P04 and the vote. Why now?"
    assert [t[a:b] for a, b in sentence_spans(t)][
        1
    ] == "This is a real argument about P04 and the vote."
    long = " ".join([t] * 3)
    chunks = chunk_message(long, 15)
    assert len(chunks) > 1 and all(c in long for c in chunks)
    assert all(c.rstrip()[-1] in ".?!" for c in chunks)


def test_reveal_beat_says_whether_the_table_learned_the_role() -> None:
    v2 = build_skeleton(games.v2_flip_game(), build_cast(games.v2_flip_game()))
    flips = [b for b in v2 if isinstance(b, RevealBeat)]
    assert flips and all(b.role_revealed for b in flips)  # day trial and night kill alike
    v1 = [
        b
        for b in build_skeleton(games.mafia_win(), build_cast(games.mafia_win()))
        if isinstance(b, RevealBeat)
    ]
    assert v1 and not any(b.role_revealed for b in v1)
    g = Path.home() / "Documents/private-blog-memory/padrino-blog/video/work/b004-g01-a1/game.json"
    if g.exists():  # the real v1 game
        rec = GameRecord.model_validate_json(g.read_text())
        real = [b for b in build_skeleton(rec, build_cast(rec)) if isinstance(b, RevealBeat)]
        assert len(real) == 3 and not any(b.role_revealed for b in real)


def test_v2_flip_nomination_trial_game() -> None:
    rec = games.v2_flip_game()
    cast = build_cast(rec, reporting_names=NAMES)
    script = build_plan(rec, cast, PlanConfig(max_thoughts=10, min_thoughts=5))
    assert validate_script(script, rec, min_thoughts=5) == []
    kinds = [b.kind for b in script.beats]
    assert "nomination" in kinds and "trial" in kinds and "vote" not in kinds
    nom1 = next(b for b in script.beats if isinstance(b, NominationBeat))
    assert nom1.nominee == "P04" and nom1.nominator == "P01"
    nom2 = [b for b in script.beats if isinstance(b, NominationBeat)][1]
    assert nom2.nominee is None  # nobody reached the bar: no trial, no defence that day
    assert sum(1 for b in script.beats if isinstance(b, TrialBeat)) == 2
    defence = [b for b in script.beats if isinstance(b, LineBeat) and b.channel == "defense"]
    assert defence and defence[0].seat == "P04"
    trial = next(b for b in script.beats if isinstance(b, TrialBeat))
    assert trial.outcome == "eliminated" and trial.tally == {"guilty": 5, "innocent": 1}
    ids = [b.id for b in script.beats]
    assert ids.index("nomination-day_1") < ids.index(defence[0].id) < ids.index("trial-day_1")
    specs = plan_clips(script, narrator_voice="Charon", narrator_style="noir")
    tl = layout(script, specs, estimate_durations(specs))
    by_id = {b.beat.id: b for b in tl.beats}
    assert by_id["trial-day_1"].state.revealed == ()  # the table learns at the reveal beat
    assert by_id["reveal-p04"].state.revealed == ()  # the flip animates inside this beat
    after = by_id["mafia-night_1"].state
    assert after.revealed == ("P04",) and after.is_night  # flip on death: the table knows P04
    assert "P05" in by_id["mafia-night_2"].state.revealed  # and the Detective's flip
    assert [m.kind for m in by_id["trial-day_1"].marks].count("trial_vote") == 6
    nominates = [m for m in by_id["nomination-day_1"].marks if m.kind == "nominate"]
    assert nominates and all(m.seat and m.target == "P04" for m in nominates)
    Timeline.model_validate_json(tl.model_dump_json())


def test_reporting_names_come_from_the_ledger_or_models_yaml() -> None:
    from padrino.mafia2video.names import reporting_names_for

    rec = games.mafia_win()
    got = reporting_names_for(rec, {"reporting_names": {"grok-4.7": "Local Name"}})
    assert set(got) <= set(games.SLUGS) and all(v for v in got.values())
    assert len(set(got.values())) == len(got)  # one persistent name per model
    cast = build_cast(rec, reporting_names=got)
    assert [c.name for c in cast if c.model_slug in got] == [
        got[c.model_slug] for c in cast if c.model_slug in got
    ]
    bare = build_cast(rec)  # no ledger entry: shown by model name
    assert all(c.name == "" for c in bare)
