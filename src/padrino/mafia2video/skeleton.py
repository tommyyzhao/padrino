"""Deterministic beats straight from the event log: phases, votes, nights, reveals.

The director may annotate and insert between these beats but never alters them,
so every mechanical fact on screen comes from the engine, not a language model.
"""

from __future__ import annotations

import re
from typing import Any

from padrino.mafia2video.schema import (
    Beat,
    CastBeat,
    CastMember,
    Finding,
    NightAction,
    NightBeat,
    OutroBeat,
    PhaseBeat,
    RevealBeat,
    TitleBeat,
    VerdictBeat,
    Vote,
    VoteBeat,
)
from padrino.mafia2video.source import GameRecord

_PHASE_RE = re.compile(r"^(DAY|NIGHT)_(\d+)")
_NUM = ("ZERO", "ONE", "TWO", "THREE", "FOUR", "FIVE", "SIX", "SEVEN", "EIGHT", "NINE", "TEN")
_ACTION = {
    "ProtectSubmitted": "protect",
    "InvestigateSubmitted": "investigate",
    "MafiaKillVoteSubmitted": "kill",
}


def phase_key(phase: str) -> str | None:
    """``DAY_2_DISCUSSION_ROUND_1`` -> ``DAY_2``; setup and night-0 phases -> None."""
    m = _PHASE_RE.match(phase)
    if m is None or (m.group(1) == "NIGHT" and m.group(2) == "0"):
        return None
    return f"{m.group(1)}_{m.group(2)}"


def _label(kind: str, day: int) -> str:
    return f"{'NIGHT' if kind == 'NIGHT' else 'DAY'} {_NUM[day] if day < len(_NUM) else day}"


def build_skeleton(record: GameRecord, cast: tuple[CastMember, ...]) -> list[Beat]:
    by_seat = {c.seat: c for c in cast}
    beats: list[Beat] = [
        TitleBeat(id="title", title="PADRINO", kicker="A TRUE STORY", subtitle=record.meta.seed),
        CastBeat(id="cast"),
    ]
    seen: set[str] = set()
    votes: dict[str, list[Vote]] = {}
    night: dict[str, dict[str, Any]] = {}

    for e in record.events:
        key = phase_key(e.phase)
        if key is None:
            continue
        kind, day = key.split("_")[0], int(key.split("_")[1])
        if key not in seen:
            seen.add(key)
            beats.append(
                PhaseBeat(
                    id=f"phase-{key.lower()}",
                    phase=key,
                    label=_label(kind, day),
                    day=day,
                    is_night=kind == "NIGHT",
                )
            )
        p = e.payload
        if e.type == "VoteSubmitted" and e.actor:
            votes.setdefault(key, []).append(
                Vote(voter=e.actor, target=None if p.get("is_abstain") else p.get("target"))
            )
        elif e.type == "DayVoteResolved":
            beats.append(
                VoteBeat(
                    id=f"vote-{key.lower()}",
                    phase=key,
                    day=day,
                    votes=tuple(votes.get(key, [])),
                    tally={str(k): int(v) for k, v in (p.get("vote_tally") or {}).items()},
                    eliminated=p.get("eliminated"),
                    reason=str(p.get("reason", "")),
                )
            )
        elif e.type in _ACTION and e.actor:
            night.setdefault(key, {"actions": [], "findings": []})["actions"].append(
                NightAction(actor=e.actor, action=_ACTION[e.type], target=p.get("target"))  # type: ignore[arg-type]
            )
        elif e.type == "DetectiveResultDelivered" and e.actor:
            night.setdefault(key, {"actions": [], "findings": []})["findings"].append(
                Finding(actor=e.actor, target=str(p.get("target")), finding=str(p.get("finding")))
            )
        elif e.type == "NightResolved":
            n = night.setdefault(key, {"actions": [], "findings": []})
            target, protected = p.get("mafia_kill_target"), p.get("protected")
            n["beat"] = NightBeat(
                id=f"night-{key.lower()}",
                phase=key,
                day=day,
                actions=tuple(n["actions"]),
                killed=p.get("eliminated"),
                saved=target if target is not None and target == protected else None,
            )
            beats.append(n["beat"])
        elif e.type == "PlayerEliminated":
            seat = str(p.get("public_player_id"))
            member = by_seat.get(seat)
            beats.append(
                RevealBeat(
                    id=f"reveal-{seat.lower()}",
                    seat=seat,
                    cause="night_kill" if p.get("cause") == "night_kill" else "day_vote",
                    role=str(p.get("role") or (member.role if member else "")),
                    faction=str(p.get("faction") or (member.faction if member else "")),
                )
            )

    # Findings arrive after NightResolved; fold them into their night beat.
    for i, b in enumerate(beats):
        if isinstance(b, NightBeat) and night.get(b.phase, {}).get("findings"):
            beats[i] = b.model_copy(update={"findings": tuple(night[b.phase]["findings"])})

    if record.meta.winner:
        beats.append(
            VerdictBeat(id="verdict", winner=record.meta.winner, reason=record.meta.reason or "")
        )
    beats.append(OutroBeat(id="outro"))
    return beats


def describe(beat: Beat, cast: tuple[CastMember, ...]) -> str:
    """One-line plain-English summary of a skeleton beat, for the director prompt."""
    name = {c.seat: f"{c.seat} ({c.model_name})" for c in cast}

    def n(s: str | None) -> str:
        return name.get(s or "", "nobody") if s else "nobody"

    if isinstance(beat, PhaseBeat):
        return f"{beat.label} begins"
    if isinstance(beat, VoteBeat):
        ballots = ", ".join(f"{v.voter}->{v.target or 'abstain'}" for v in beat.votes)
        out = n(beat.eliminated) if beat.eliminated else f"no one ({beat.reason})"
        return f"day vote [{ballots}]; tally {beat.tally}; eliminated {out}"
    if isinstance(beat, NightBeat):
        acts = ", ".join(f"{a.actor} {a.action} {a.target}" for a in beat.actions)
        res = f"killed {n(beat.killed)}" if beat.killed else "no one died"
        if beat.saved:
            res += f"; Doctor saved {n(beat.saved)}"
        finds = ", ".join(f"{f.actor} learns {f.target} is {f.finding}" for f in beat.findings)
        return f"night actions [{acts}]; {res}" + (f"; {finds}" if finds else "")
    if isinstance(beat, RevealBeat):
        how = "voted out" if beat.cause == "day_vote" else "killed in the night"
        return f"{n(beat.seat)} {how}; revealed {beat.role} ({beat.faction})"
    if isinstance(beat, VerdictBeat):
        return f"game over: {beat.winner} wins ({beat.reason})"
    return beat.kind
