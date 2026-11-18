"""Nomination and trial resolvers for ``NOMINATION_TRIAL`` rulesets (mini7_v2).

Pure functions over a `GameState` and per-seat `Action` submissions.

Nomination: each living seat may nominate one other living seat. A trial needs a
unique top nominee with at least ``threshold`` nominations; a tie at the top, or a
top count below the threshold, means no trial.

Trial vote: every living seat except the accused votes GUILTY, INNOCENT or
ABSTAIN (a missing or invalid submission counts as ABSTAIN). The accused is
eliminated only if GUILTY is more than half of the eligible voters, i.e.
``guilty >= eligible // 2 + 1``; ABSTAIN counts as not guilty.
"""

from __future__ import annotations

from collections.abc import Mapping

from pydantic import BaseModel, ConfigDict

from padrino.core.engine.actions import Action
from padrino.core.engine.state import GameState
from padrino.core.enums import ActionType

REASON_TRIAL_CALLED = "trial_called"
REASON_NO_NOMINATIONS = "no_nominations"
REASON_BELOW_THRESHOLD = "below_threshold"
REASON_NOMINATION_TIE = "tie"
REASON_GUILTY_MAJORITY = "guilty_majority"
REASON_NO_MAJORITY = "no_guilty_majority"


class NominationResult(BaseModel):
    """Outcome of resolving the nomination phase. Immutable."""

    model_config = ConfigDict(frozen=True)

    accused: str | None
    nomination_tally: dict[str, int]
    reason: str


class TrialResult(BaseModel):
    """Outcome of resolving a trial vote. Immutable."""

    model_config = ConfigDict(frozen=True)

    accused: str
    guilty: int
    innocent: int
    abstain: int
    eligible_voters: int
    guilty_threshold: int
    eliminated: str | None
    reason: str


def resolve_nominations(
    state: GameState,
    submissions: Mapping[str, Action],
    threshold: int,
) -> NominationResult:
    """Tally nominations and decide whether anyone goes on trial."""
    living = {s.public_player_id for s in state.seats if s.alive}
    tally: dict[str, int] = {}
    for seat in state.seats:
        if not seat.alive:
            continue
        action = submissions.get(seat.public_player_id)
        if action is None or action.type is not ActionType.NOMINATE:
            continue
        target = action.target
        if target is None or target == seat.public_player_id or target not in living:
            continue
        tally[target] = tally.get(target, 0) + 1

    if not tally:
        return NominationResult(accused=None, nomination_tally={}, reason=REASON_NO_NOMINATIONS)
    top = max(tally.values())
    leaders = [pid for pid, count in tally.items() if count == top]
    if len(leaders) > 1:
        return NominationResult(accused=None, nomination_tally=tally, reason=REASON_NOMINATION_TIE)
    if top < threshold:
        return NominationResult(accused=None, nomination_tally=tally, reason=REASON_BELOW_THRESHOLD)
    return NominationResult(accused=leaders[0], nomination_tally=tally, reason=REASON_TRIAL_CALLED)


def resolve_trial_vote(
    state: GameState,
    accused: str,
    submissions: Mapping[str, Action],
) -> TrialResult:
    """Count the verdicts of the eligible voters (living seats minus the accused)."""
    guilty = 0
    innocent = 0
    eligible = 0
    for seat in state.seats:
        if not seat.alive or seat.public_player_id == accused:
            continue
        eligible += 1
        action = submissions.get(seat.public_player_id)
        if action is None:
            continue
        if action.type is ActionType.GUILTY:
            guilty += 1
        elif action.type is ActionType.INNOCENT:
            innocent += 1
    threshold = eligible // 2 + 1
    convicted = guilty >= threshold
    return TrialResult(
        accused=accused,
        guilty=guilty,
        innocent=innocent,
        abstain=eligible - guilty - innocent,
        eligible_voters=eligible,
        guilty_threshold=threshold,
        eliminated=accused if convicted else None,
        reason=REASON_GUILTY_MAJORITY if convicted else REASON_NO_MAJORITY,
    )


__all__ = [
    "REASON_BELOW_THRESHOLD",
    "REASON_GUILTY_MAJORITY",
    "REASON_NOMINATION_TIE",
    "REASON_NO_MAJORITY",
    "REASON_NO_NOMINATIONS",
    "REASON_TRIAL_CALLED",
    "NominationResult",
    "TrialResult",
    "resolve_nominations",
    "resolve_trial_vote",
]
