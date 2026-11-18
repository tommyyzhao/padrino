"""Phase-sequence finite state machine for mini7-style rulesets.

`next_phase` is a pure function from the current phase + ruleset constants to
the next phase. It never reads state — terminal transitions driven by win
conditions are the resolver's responsibility; this FSM only enforces the
turn-order skeleton up to `MAX_DAYS`.

Sequence (per `docs/prd/v1-benchmark.md` §5.3):
    SETUP
      -> NIGHT_0_MAFIA_INTRO
      -> DAY_1_DISCUSSION_ROUND_1 .. ROUND_3
      -> DAY_1_VOTE
      -> NIGHT_1_MAFIA_DISCUSSION
      -> NIGHT_1_ACTIONS
      -> DAY_2_... (repeat through MAX_DAYS)
      -> TERMINAL

A ruleset declaring ``DAY_STRUCTURE = "NOMINATION_TRIAL"`` (``mini7_v2``) replaces
``DAY_n_VOTE`` with ``DAY_n_NOMINATION -> DAY_n_DEFENSE -> DAY_n_TRIAL_VOTE``.
`next_phase` always walks all three; :func:`next_phase_for_state` skips DEFENSE and
TRIAL_VOTE on a day nobody was put on trial.
"""

from __future__ import annotations

from typing import Final, Protocol

from padrino.core.engine.state import GameState, Phase
from padrino.core.enums import PhaseKind

DAY_STRUCTURE_PLURALITY: Final[str] = "PLURALITY"
DAY_STRUCTURE_NOMINATION_TRIAL: Final[str] = "NOMINATION_TRIAL"


def day_structure_of(ruleset: object) -> str:
    """Return the ruleset's declared day structure (``PLURALITY`` when undeclared)."""
    return str(getattr(ruleset, "DAY_STRUCTURE", DAY_STRUCTURE_PLURALITY))


class Ruleset(Protocol):
    """Structural ruleset interface required by the phase FSM."""

    MAX_DAYS: int
    DISCUSSION_ROUNDS_PER_DAY: int


def next_phase(current: Phase, ruleset: Ruleset) -> Phase:
    """Return the phase that follows `current` under `ruleset`'s schedule.

    Raises `ValueError` if `current` is already `TERMINAL` or if its fields are
    inconsistent with the schedule (e.g. an out-of-range discussion round).
    """
    kind = current.kind
    day = current.day
    rnd = current.round
    rounds_per_day = ruleset.DISCUSSION_ROUNDS_PER_DAY
    max_days = ruleset.MAX_DAYS

    if kind is PhaseKind.SETUP:
        return Phase(kind=PhaseKind.NIGHT_0_MAFIA_INTRO, day=0, round=0)

    if kind is PhaseKind.NIGHT_0_MAFIA_INTRO:
        return Phase(kind=PhaseKind.DAY_DISCUSSION, day=1, round=1)

    if kind is PhaseKind.DAY_DISCUSSION:
        if rnd < 1 or rnd > rounds_per_day:
            raise ValueError(f"invalid discussion round {rnd} for day {day}")
        if rnd < rounds_per_day:
            return Phase(kind=PhaseKind.DAY_DISCUSSION, day=day, round=rnd + 1)
        if day_structure_of(ruleset) == DAY_STRUCTURE_NOMINATION_TRIAL:
            return Phase(kind=PhaseKind.DAY_NOMINATION, day=day, round=0)
        return Phase(kind=PhaseKind.DAY_VOTE, day=day, round=0)

    if kind is PhaseKind.DAY_VOTE:
        return Phase(kind=PhaseKind.NIGHT_MAFIA_DISCUSSION, day=day, round=0)

    if kind is PhaseKind.DAY_NOMINATION:
        return Phase(kind=PhaseKind.DAY_DEFENSE, day=day, round=0)

    if kind is PhaseKind.DAY_DEFENSE:
        return Phase(kind=PhaseKind.DAY_TRIAL_VOTE, day=day, round=0)

    if kind is PhaseKind.DAY_TRIAL_VOTE:
        return Phase(kind=PhaseKind.NIGHT_MAFIA_DISCUSSION, day=day, round=0)

    if kind is PhaseKind.NIGHT_MAFIA_DISCUSSION:
        return Phase(kind=PhaseKind.NIGHT_ACTIONS, day=day, round=0)

    if kind is PhaseKind.NIGHT_ACTIONS:
        if day >= max_days:
            return Phase(kind=PhaseKind.TERMINAL, day=day, round=0)
        return Phase(kind=PhaseKind.DAY_DISCUSSION, day=day + 1, round=1)

    if kind is PhaseKind.TERMINAL:
        raise ValueError("no phase follows TERMINAL")

    raise ValueError(f"unhandled phase kind: {kind!r}")


def next_phase_for_state(state: GameState, ruleset: Ruleset) -> Phase:
    """`next_phase` from ``state.current_phase``, skipping a trial nobody was put on.

    DEFENSE and TRIAL_VOTE only run when the nomination phase left an accused on
    ``state``; otherwise the day ends with no elimination.
    """
    phase = next_phase(state.current_phase, ruleset)
    while phase.kind in (PhaseKind.DAY_DEFENSE, PhaseKind.DAY_TRIAL_VOTE) and state.accused is None:
        phase = next_phase(phase, ruleset)
    return phase
