"""Synthetic 7-seat games for mafia2video tests (no network, no database)."""

from __future__ import annotations

from typing import Any

from padrino.mafia2video.schema import GameMeta
from padrino.mafia2video.source import EventRecord, GameRecord, SeatRecord, Thought

SLUGS = [
    "cc/claude-sonnet-5-5",
    "cc/claude-haiku-5-5",
    "cc/claude-opus-5-5",
    "minimax/MiniMax-M3.1-Flash",
    "muse/muse-spark-1.3-contributor",
    "gcli/grok-4.7",
    "cx/gpt-6-luna",
]
ROLES = [
    ("DOCTOR", "TOWN"),
    ("VILLAGER", "TOWN"),
    ("VILLAGER", "TOWN"),
    ("VILLAGER", "TOWN"),
    ("DETECTIVE", "TOWN"),
    ("MAFIA_GOON", "MAFIA"),
    ("MAFIA_GOON", "MAFIA"),
]
SEATS = [f"P0{i + 1}" for i in range(7)]


class _Log:
    def __init__(self) -> None:
        self.events: list[EventRecord] = []
        self.thoughts: list[Thought] = []

    def add(self, type_: str, phase: str, actor: str | None = None, **payload: Any) -> int:
        seq = len(self.events)
        vis = (
            "PRIVATE"
            if type_ in ("PrivateMessageSubmitted", "MafiaKillVoteSubmitted")
            else "PUBLIC"
        )
        self.events.append(
            EventRecord(
                seq=seq, type=type_, phase=phase, visibility=vis, actor=actor, payload=payload
            )
        )
        return seq

    def talk(self, phase: str, seat: str, text: str) -> None:
        self.add("PublicMessageSubmitted", phase, seat, text=text)

    def think(self, seat: str, phase: str, text: str) -> None:
        self.thoughts.append(Thought(seat=seat, phase=phase, text=text))


def _day(
    log: _Log, n: int, alive: list[str], lynch: str, roles: dict[str, tuple[str, str]]
) -> None:
    for r in (1, 2):
        ph = f"DAY_{n}_DISCUSSION_ROUND_{r}"
        log.add("PhaseStarted", ph, day=n, round=r)
        for s in alive:
            log.talk(
                ph,
                s,
                f"Hi all, {s} here. Day {n} round {r} and I think {lynch} has dodged every "
                f"direct question so far. Nobody has explained that vote on {alive[0]} yet. "
                "Please answer plainly before we vote.",
            )
            log.think(s, ph, f"Push {lynch} without revealing my own role on day {n}.")
    vp = f"DAY_{n}_VOTE"
    log.add("PhaseStarted", vp, day=n)
    for s in alive:
        log.talk(vp, s, f"{s} voting {lynch}. The pattern on day {n} still points there.")
        log.add("VoteSubmitted", vp, s, target=lynch, is_abstain=False)
        log.think(s, vp, f"Vote {lynch}: they never answered the direct question.")
    log.add(
        "DayVoteResolved",
        vp,
        eliminated=lynch,
        vote_tally={lynch: len(alive)},
        reason="unique_plurality",
    )
    role, faction = roles[lynch]
    log.add(
        "PlayerEliminated", vp, public_player_id=lynch, role=role, faction=faction, cause="day_vote"
    )


def _night(
    log: _Log,
    n: int,
    mafia: list[str],
    kill: str,
    *,
    protect: tuple[str, str] | None,
    investigate: tuple[str, str, str] | None,
    revealed: bool = False,
) -> None:
    cp = f"NIGHT_{n}_MAFIA_DISCUSSION"
    log.add("PhaseStarted", cp, day=n)
    for m in mafia:
        log.add(
            "PrivateMessageSubmitted",
            cp,
            m,
            text=f"Night {n}: we take {kill}. They have been closest to the truth. Keep it quiet.",
        )
        log.think(m, cp, f"Align the kill on {kill}.")
    ap = f"NIGHT_{n}_ACTIONS"
    log.add("PhaseStarted", ap, day=n)
    if protect:
        log.add("ProtectSubmitted", ap, protect[0], target=protect[1])
    if investigate:
        log.add("InvestigateSubmitted", ap, investigate[0], target=investigate[1])
    for m in mafia:
        log.add("MafiaKillVoteSubmitted", ap, m, target=kill)
    saved = protect is not None and protect[1] == kill
    log.add(
        "NightResolved",
        ap,
        eliminated=None if saved else kill,
        protected=protect[1] if protect else None,
        mafia_kill_target=kill,
    )
    if not saved:
        role, faction = dict(zip(SEATS, ROLES, strict=True))[kill]
        log.add(
            "PlayerEliminated",
            ap,
            public_player_id=kill,
            role=role,
            faction=faction,
            cause="night_kill",
            role_revealed=True if revealed else None,
        )
    if investigate:
        log.add(
            "DetectiveResultDelivered",
            ap,
            investigate[0],
            target=investigate[1],
            finding=investigate[2],
        )


def _record(log: _Log, ruleset: str, winner: str, reason: str, days: int) -> GameRecord:
    return GameRecord(
        meta=GameMeta(
            game_id="g", seed="t-seed", ruleset_id=ruleset, winner=winner, reason=reason, days=days
        ),
        seats=tuple(
            SeatRecord(seat=s, seat_index=i, model_slug=SLUGS[i], role=r, faction=f)
            for i, (s, (r, f)) in enumerate(zip(SEATS, ROLES, strict=True))
        ),
        events=tuple(log.events),
        thoughts=tuple(log.thoughts),
    )


def _start(log: _Log) -> dict[str, tuple[str, str]]:
    log.add("GameCreated", "SETUP", ruleset_id="x")
    log.add("RolesAssigned", "SETUP")
    log.add("PhaseStarted", "NIGHT_0_MAFIA_INTRO", day=0)
    for m in ("P06", "P07"):
        log.add(
            "PrivateMessageSubmitted",
            "NIGHT_0_MAFIA_INTRO",
            m,
            text="Hello partner. We stay quiet on day one and never vote together.",
        )
    log.think("P06", "NIGHT_0_MAFIA_INTRO", "Introduce myself and set a low-profile plan.")
    return dict(zip(SEATS, ROLES, strict=True))


def mafia_win(ruleset: str = "mini7_v1") -> GameRecord:
    """D1 lynch villager P04; N1 Mafia kill the Detective P05; D2 lynch P03; N2 kill P01: parity."""
    log = _Log()
    roles = _start(log)
    _day(log, 1, SEATS, "P04", roles)
    _night(
        log, 1, ["P06", "P07"], "P05", protect=("P01", "P03"), investigate=("P05", "P06", "MAFIA")
    )
    alive = [s for s in SEATS if s not in ("P04", "P05")]
    _day(log, 2, alive, "P03", roles)
    alive = [s for s in alive if s != "P03"]
    _night(log, 2, ["P06", "P07"], "P01", protect=("P01", "P02"), investigate=None)
    log.add("GameTerminated", "NIGHT_2_ACTIONS", winner="MAFIA", reason="PARITY_REACHED")
    return _record(log, ruleset, "MAFIA", "PARITY_REACHED", 2)


def day1_mafia_lynch(ruleset: str = "mini7_v1") -> GameRecord:
    """D1 the town lynches Mafia P06; N1 the lone Mafia kills the Doctor; D2 lynch P07: Town wins."""
    log = _Log()
    roles = _start(log)
    _day(log, 1, SEATS, "P06", roles)
    _night(log, 1, ["P07"], "P01", protect=("P01", "P01"), investigate=("P05", "P07", "MAFIA"))
    alive = [s for s in SEATS if s != "P06"]
    _day(log, 2, alive, "P07", roles)
    log.add("GameTerminated", "DAY_2_VOTE", winner="TOWN", reason="ALL_MAFIA_ELIMINATED")
    return _record(log, ruleset, "TOWN", "ALL_MAFIA_ELIMINATED", 2)


def v2_flip_game() -> GameRecord:
    """mini7_v2: D1 nominations put P04 on trial, defence, trial lynch (role flips, a villager);
    N1 kills Detective P05 (flip); D2 nobody reaches the nomination bar; D3 P06 lynched; Town wins."""
    log = _Log()
    roles = _start(log)

    def day(n: int, alive: list[str], accused: str | None, guilty: list[str]) -> None:
        ph = f"DAY_{n}_DISCUSSION_ROUND_1"
        log.add("PhaseStarted", ph, day=n, round=1)
        for s in alive:
            log.talk(
                ph,
                s,
                f"Hi all, {s} here. Day {n}: the table still has not explained who pushed "
                "the early wagon. I want a straight answer from everyone.",
            )
            log.think(s, ph, "Watch who deflects the straight question.")
        npn = f"DAY_{n}_NOMINATION"
        log.add("PhaseStarted", npn, day=n)
        tally: dict[str, int] = {}
        for s in alive:
            tgt = accused if accused and s != accused else None
            log.add("NominationSubmitted", npn, s, target=tgt)
            if tgt:
                tally[tgt] = tally.get(tgt, 0) + 1
        log.add(
            "NominationResolved", npn, accused=accused, nomination_tally=tally,
            reason="unique_top" if accused else "below_threshold",
        )  # fmt: skip
        if accused is None:
            return
        dp = f"DAY_{n}_DEFENSE"
        log.add("PhaseStarted", dp, day=n)
        log.talk(
            dp, accused, "I am not hiding anything. Look at who benefits from my removal today."
        )
        tp = f"DAY_{n}_TRIAL_VOTE"
        log.add("PhaseStarted", tp, day=n)
        g = 0
        for s in alive:
            if s == accused:
                continue
            v = "GUILTY" if s in guilty else "INNOCENT"
            g += v == "GUILTY"
            log.add("TrialVoteSubmitted", tp, s, verdict=v)
        log.add(
            "TrialResolved", tp, accused=accused, guilty=g, innocent=len(alive) - 1 - g, abstain=0,
            eligible_voters=len(alive) - 1, guilty_threshold=(len(alive) - 1) // 2 + 1,
            eliminated=accused if g > (len(alive) - 1) // 2 else None,
            reason="guilty" if g > (len(alive) - 1) // 2 else "not_guilty",
        )  # fmt: skip
        if g > (len(alive) - 1) // 2:
            role, faction = roles[accused]
            log.add(
                "PlayerEliminated", tp, public_player_id=accused, role=role, faction=faction,
                cause="day_vote", role_revealed=True,
            )  # fmt: skip

    day(1, SEATS, "P04", ["P01", "P02", "P03", "P06", "P07"])
    _night(
        log, 1, ["P06", "P07"], "P05", protect=("P01", "P03"), investigate=("P05", "P06", "MAFIA"),
        revealed=True,
    )  # fmt: skip
    alive = [s for s in SEATS if s not in ("P04", "P05")]
    day(2, alive, None, [])
    _night(log, 2, ["P06", "P07"], "P02", protect=("P01", "P02"), investigate=None, revealed=True)
    day(3, alive, "P06", ["P01", "P02", "P03", "P07"])
    log.add("GameTerminated", "DAY_3_TRIAL_VOTE", winner="TOWN", reason="ALL_MAFIA_ELIMINATED")
    return _record(log, "mini7_v2", "TOWN", "ALL_MAFIA_ELIMINATED", 3)


def named(record: GameRecord, names: dict[str, str]) -> GameRecord:
    """Return ``record`` with ``names`` ({seat: name}) recorded in its RolesAssigned event."""
    events = tuple(
        e.model_copy(update={"payload": {**e.payload, "seat_names": names}})
        if e.type == "RolesAssigned"
        else e
        for e in record.events
    )
    return record.model_copy(update={"events": events})
