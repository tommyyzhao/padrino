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
    ChatMessage,
    Finding,
    MafiaChatBeat,
    NightAction,
    NightBeat,
    NominationBeat,
    OutroBeat,
    RevealBeat,
    TitleBeat,
    TrialBeat,
    TrialVote,
    VerdictBeat,
    Vote,
    VoteBeat,
)
from padrino.mafia2video.source import GameRecord

_PHASE_RE = re.compile(r"^(DAY|NIGHT)_(\d+)")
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


_NIGHT_CHAT_RE = re.compile(r"^NIGHT_(\d+)_MAFIA")
_VERDICT = {"GUILTY": "guilty", "INNOCENT": "innocent"}


def chat_key(phase: str) -> str | None:
    """``NIGHT_0_MAFIA_INTRO`` -> ``NIGHT_0``; anything that is not a Mafia chat phase -> None."""
    m = _NIGHT_CHAT_RE.match(phase)
    return f"NIGHT_{m.group(1)}" if m else None


def name_of(cast: tuple[CastMember, ...], seat: str | None) -> str:
    c = next((c for c in cast if c.seat == seat), None)
    return "nobody" if seat is None else (c.name or c.model_name) if c else seat


def build_skeleton(record: GameRecord, cast: tuple[CastMember, ...]) -> list[Beat]:
    """Title, cast, then only what the engine did: Mafia chats, votes, nights, reveals, verdict.

    There are no phase cards: the board carries the phase label, and the narrator never
    announces a day or night.
    """
    by_seat = {c.seat: c for c in cast}
    beats: list[Beat] = [
        TitleBeat(id="title", title="PADRINO", kicker="A TRUE STORY", subtitle=record.meta.seed),
        CastBeat(id="cast"),
    ]
    chats: dict[str, list[ChatMessage]] = {}
    for e in record.events:
        key = chat_key(e.phase)
        if key and e.type == "PrivateMessageSubmitted" and e.actor in by_seat:
            chats.setdefault(key, []).append(
                ChatMessage(seat=e.actor, text=str(e.payload.get("text", "")), seq=e.seq)
            )
    votes: dict[str, list[Vote]] = {}
    noms: dict[str, list[Vote]] = {}
    trial: dict[str, list[TrialVote]] = {}
    night: dict[str, dict[str, Any]] = {}
    chat_done: set[str] = set()

    for e in record.events:
        p = e.payload
        ckey = chat_key(e.phase)
        if ckey and ckey in chats and ckey not in chat_done and e.type == "PrivateMessageSubmitted":
            chat_done.add(ckey)
            day = int(ckey.split("_")[1])
            beats.append(
                MafiaChatBeat(
                    id=f"mafia-{ckey.lower()}", phase=e.phase, day=day, messages=tuple(chats[ckey])
                )
            )
            continue
        key = phase_key(e.phase)
        if key is None:
            continue
        day = int(key.split("_")[1])
        if e.type == "VoteSubmitted" and e.actor:
            votes.setdefault(key, []).append(
                Vote(voter=e.actor, target=None if p.get("is_abstain") else p.get("target"))
            )
        elif e.type == "NominationSubmitted" and e.actor:
            noms.setdefault(key, []).append(Vote(voter=e.actor, target=p.get("target")))
        elif e.type == "NominationResolved":
            accused = p.get("accused")
            first = next((v.voter for v in noms.get(key, []) if v.target == accused), None)
            beats.append(
                NominationBeat(
                    id=f"nomination-{key.lower()}",
                    phase=key,
                    day=day,
                    nominator=first if accused else None,
                    nominee=accused,
                    nominations=tuple(noms.get(key, [])),
                    tally={str(k): int(v) for k, v in (p.get("nomination_tally") or {}).items()},
                    reason=str(p.get("reason", "")),
                )
            )
        elif e.type == "TrialVoteSubmitted" and e.actor:
            trial.setdefault(key, []).append(
                TrialVote(voter=e.actor, verdict=_VERDICT.get(str(p.get("verdict"))))  # type: ignore[arg-type]
            )
        elif e.type == "TrialResolved":
            gone = p.get("eliminated")
            beats.append(
                TrialBeat(
                    id=f"trial-{key.lower()}",
                    phase=key,
                    day=day,
                    nominee=str(p.get("accused")),
                    outcome="eliminated" if gone else "acquitted",
                    eliminated=gone,
                    votes=tuple(trial.get(key, [])),
                    tally={
                        "guilty": int(p.get("guilty", 0)),
                        "innocent": int(p.get("innocent", 0)),
                    },
                )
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
            kills = {a.target for a in n["actions"] if a.action == "kill"}
            n["beat"] = NightBeat(
                id=f"night-{key.lower()}",
                phase=key,
                day=day,
                actions=tuple(n["actions"]),
                killed=p.get("eliminated"),
                saved=target if target is not None and target == protected else None,
                split=target is None and len(kills) > 1,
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
                    role_revealed=p.get("role_revealed") is True,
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

    def n(s: str | None) -> str:
        return f"{s} ({name_of(cast, s)})" if s else "nobody"

    if isinstance(beat, MafiaChatBeat):
        return f"the Mafia talk privately ({len(beat.messages)} messages) on {beat.phase}"
    if isinstance(beat, VoteBeat):
        ballots = ", ".join(f"{v.voter}->{v.target or 'abstain'}" for v in beat.votes)
        out = n(beat.eliminated) if beat.eliminated else f"no one ({beat.reason})"
        return f"day vote [{ballots}]; tally {beat.tally}; eliminated {out}"
    if isinstance(beat, NominationBeat):
        who = n(beat.nominee) if beat.nominee else f"no one ({beat.reason})"
        return f"nominations {beat.tally}; on trial: {who}"
    if isinstance(beat, TrialBeat):
        out = f"{n(beat.eliminated)} eliminated" if beat.eliminated else "spared"
        return f"trial of {n(beat.nominee)}: guilty {beat.tally}; {out}"
    if isinstance(beat, NightBeat):
        acts = ", ".join(f"{a.actor} {a.action} {a.target}" for a in beat.actions)
        res = f"killed {n(beat.killed)}" if beat.killed else "no one died"
        if beat.split:
            res += "; the Mafia named different targets, so nobody was chosen"
        if beat.saved:
            res += f"; Doctor saved {n(beat.saved)}"
        finds = ", ".join(f"{f.actor} learns {f.target} is {f.finding}" for f in beat.findings)
        return f"night actions [{acts}]; {res}" + (f"; {finds}" if finds else "")
    if isinstance(beat, RevealBeat):
        how = "voted out" if beat.cause == "day_vote" else "killed in the night"
        return f"{n(beat.seat)} {how}; role {beat.role} ({beat.faction})"
    if isinstance(beat, VerdictBeat):
        return f"game over: {beat.winner} wins ({beat.reason})"
    return beat.kind
