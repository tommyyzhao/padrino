"""Director validation, skeleton and layout on a tiny synthetic game (no network)."""

from __future__ import annotations

from padrino.mafia2video.cast import build_cast
from padrino.mafia2video.director import locate
from padrino.mafia2video.plan import PlanConfig, build_plan
from padrino.mafia2video.schema import GameMeta, NightBeat, OutroBeat, RevealBeat
from padrino.mafia2video.skeleton import build_skeleton
from padrino.mafia2video.source import EventRecord, GameRecord, SeatRecord, Thought
from padrino.mafia2video.timeline import layout, plan_clips, speakable
from padrino.model_names import pretty_model_name

SLUGS = ["cc/claude-sonnet-5-5", "cx/gpt-6-luna", "gcli/grok-4.7", "cc/claude-sonnet-5-5"]
ROLES = [("DOCTOR", "TOWN"), ("VILLAGER", "TOWN"), ("MAFIA_GOON", "MAFIA"), ("DETECTIVE", "TOWN")]


def _ev(
    seq: int, type_: str, phase: str, actor: str | None = None, **payload: object
) -> EventRecord:
    vis = "PRIVATE" if "Private" in type_ else "PUBLIC"
    return EventRecord(
        seq=seq, type=type_, phase=phase, visibility=vis, actor=actor, payload=payload
    )


def _record() -> GameRecord:
    d1, v1, n1, d2, v2 = (
        "DAY_1_DISCUSSION_ROUND_1",
        "DAY_1_VOTE",
        "NIGHT_1_ACTIONS",
        "DAY_2_DISCUSSION_ROUND_1",
        "DAY_2_VOTE",
    )
    events = [
        _ev(0, "GameCreated", "SETUP"),
        _ev(1, "PhaseStarted", d1, day=1),
        _ev(
            2,
            "PublicMessageSubmitted",
            d1,
            "P01",
            text="Morning, all. I have no info yet \u2014 let\u2019s talk.",
        ),
        _ev(3, "PrivateMessageSubmitted", d1, "P03", text="Keep it quiet and vote P02."),
        _ev(4, "VoteSubmitted", v1, "P01", target="P02", is_abstain=False),
        _ev(5, "VoteSubmitted", v1, "P03", target="P02", is_abstain=False),
        _ev(6, "VoteSubmitted", v1, "P04", target=None, is_abstain=True),
        _ev(
            7,
            "DayVoteResolved",
            v1,
            eliminated="P02",
            vote_tally={"P02": 2},
            reason="unique_plurality",
        ),
        _ev(
            8,
            "PlayerEliminated",
            v1,
            public_player_id="P02",
            cause="day_vote",
            role="VILLAGER",
            faction="TOWN",
        ),
        _ev(9, "ProtectSubmitted", n1, "P01", target="P04"),
        _ev(10, "InvestigateSubmitted", n1, "P04", target="P03"),
        _ev(11, "MafiaKillVoteSubmitted", n1, "P03", target="P04"),
        _ev(12, "NightResolved", n1, eliminated=None, protected="P04", mafia_kill_target="P04"),
        _ev(13, "DetectiveResultDelivered", n1, "P04", target="P03", finding="MAFIA"),
        _ev(14, "PublicMessageSubmitted", d2, "P04", text="I am the detective. P03 is MAFIA."),
        _ev(15, "VoteSubmitted", v2, "P04", target="P03", is_abstain=False),
        _ev(
            16,
            "DayVoteResolved",
            v2,
            eliminated="P03",
            vote_tally={"P03": 1},
            reason="unique_plurality",
        ),
        _ev(
            17,
            "PlayerEliminated",
            v2,
            public_player_id="P03",
            cause="day_vote",
            role="MAFIA_GOON",
            faction="MAFIA",
        ),
        _ev(18, "GameTerminated", v2, winner="TOWN", reason="ALL_MAFIA_ELIMINATED"),
    ]
    return GameRecord(
        meta=GameMeta(
            game_id="g",
            seed="test-seed",
            ruleset_id="mini7_v1",
            winner="TOWN",
            reason="ALL_MAFIA_ELIMINATED",
            days=2,
        ),
        seats=tuple(
            SeatRecord(seat=f"P0{i + 1}", seat_index=i, model_slug=s, role=r, faction=f)
            for i, (s, (r, f)) in enumerate(zip(SLUGS, ROLES, strict=True))
        ),
        events=tuple(events),
        thoughts=(Thought(seat="P03", phase=n1, text="Kill the detective before they talk."),),
    )


def test_cast_names_voices_and_fates() -> None:
    cast = build_cast(_record())
    assert [c.model_name for c in cast] == [
        "Claude Sonnet 5.5",
        "GPT-6 Luna",
        "Grok 4.7",
        "Claude Sonnet 5.5",
    ]
    assert cast[0].voice != cast[3].voice  # same model twice gets a spare voice
    assert cast[1].fate is not None and cast[1].fate.day == 1 and cast[0].fate is None
    assert pretty_model_name("x/foo-bar-2-1") == "Foo Bar 2.1"


def test_skeleton_facts_come_from_the_log() -> None:
    record = _record()
    beats = build_skeleton(record, build_cast(record))
    night = next(b for b in beats if isinstance(b, NightBeat))
    assert night.saved == "P04" and night.killed is None
    assert [(f.target, f.finding) for f in night.findings] == [("P03", "MAFIA")]
    assert [b.seat for b in beats if isinstance(b, RevealBeat)] == ["P02", "P03"]
    assert beats[0].kind == "title" and beats[-1].kind == "outro"


def test_locate_is_typography_tolerant_but_exact() -> None:
    src = "Morning, all. I have no info yet \u2014 let\u2019s talk."
    assert (
        locate("I have no info yet - let's talk", src)
        == "I have no info yet \u2014 let\u2019s talk"
    )
    assert locate("...no info yet", src) == "no info yet"
    assert locate("I have info", src) is None


def test_layout_is_one_clock_with_no_overlaps() -> None:
    record = _record()
    cast = build_cast(record)
    script = build_plan(record, cast, PlanConfig(max_thoughts=2, min_thoughts=0))
    specs = plan_clips(script, narrator_voice="Charon", narrator_style="noir")
    tl = layout(script, specs, {s.id: 1.0 for s in specs})
    assert tl.duration > 0 and len(tl.clips) == len(specs)
    starts = [c.t0 for c in tl.clips]
    assert starts == sorted(starts)
    assert all(a.t1 <= b.t0 + 1e-6 for a, b in zip(tl.clips, tl.clips[1:], strict=False))
    reveal_p03 = next(tb for tb in tl.beats if tb.beat.id == "reveal-p03")
    assert "P02" in reveal_p03.state.dead and "P03" in reveal_p03.state.alive
    assert isinstance(script.beats[-1], OutroBeat) and script.beats[-1].credits


def test_speakable_expands_log_shorthand_only() -> None:
    assert speakable("withholding hard claim in R3 until N2") == (
        "withholding hard claim in round 3 until night 2"
    )
    assert speakable("P03 voted P07 on Day 1") == "P03 voted P07 on Day 1"
