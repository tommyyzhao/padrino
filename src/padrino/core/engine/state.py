"""Frozen Pydantic state models for the deterministic engine.

`Seat`, `Phase`, and `GameState` are immutable snapshots that resolvers operate
on. Mutation must produce a new `GameState` via `model_copy(update=...)` — never
in-place edits.
"""

from __future__ import annotations

from typing import Final, Literal

from pydantic import BaseModel, ConfigDict

from padrino.core.enums import Faction, PhaseKind, Role, SeatKind

JANITOR_CLEAN_SHOT_CAP: Final[int] = 1
FRAMER_FRAME_SHOT_CAP: Final[int] = 1


class QueuedInspection(BaseModel):
    """Detective investigation result queued for next-day delivery."""

    model_config = ConfigDict(frozen=True)

    target: str
    finding: Literal["MAFIA", "TOWN"]


class Seat(BaseModel):
    """Per-player game state. Immutable."""

    model_config = ConfigDict(frozen=True)

    public_player_id: str
    seat_index: int
    role: Role
    faction: Faction
    alive: bool
    death_phase: str | None = None
    last_protected_target: str | None = None
    queued_inspection_result: QueuedInspection | None = None
    # Wave 9 (US-121): who occupies the seat, as pure provenance data. Defaults
    # to None so replaying a pre-Wave-9 event log reproduces identical state and
    # mechanics are entirely unaffected.
    seat_kind: SeatKind | None = None
    # US-177: None means the role's default shot cap has not been materialized
    # yet, preserving legacy seat payloads and hand-built Janitor states.
    janitor_clean_shots_remaining: int | None = None
    # US-178: same lazy materialization pattern for Framer's one successful mark.
    framer_frame_shots_remaining: int | None = None
    # In-game display name (``RolesAssigned.seat_names``). Presentation only:
    # engine ids stay ``P0N`` and no mechanic reads it. None = unnamed seat.
    display_name: str | None = None


class Phase(BaseModel):
    """Phase identifier within a game. Immutable."""

    model_config = ConfigDict(frozen=True)

    kind: PhaseKind
    day: int
    round: int


class GameState(BaseModel):
    """Complete game snapshot. Immutable."""

    model_config = ConfigDict(frozen=True)

    ruleset_id: str
    game_id: str
    game_seed: str
    current_phase: Phase
    seats: tuple[Seat, ...]
    day: int
    terminal_result: str | None = None
    terminal_reason: str | None = None
    win_condition_triggers: tuple[str, ...] = ()
    # NOMINATION_TRIAL rulesets: the seat on trial between ``NominationResolved``
    # and ``TrialResolved``; None otherwise (always None for plurality rulesets).
    accused: str | None = None

    def living_seats(self) -> list[Seat]:
        """Return every seat with `alive=True`, preserving seat order."""
        return [s for s in self.seats if s.alive]

    def living_seats_by_faction(self, faction: Faction) -> list[Seat]:
        """Return living seats belonging to `faction`."""
        return [s for s in self.seats if s.alive and s.faction == faction]

    def seat_by_public_id(self, public_player_id: str) -> Seat | None:
        """Return the seat with the given public id, or None if absent."""
        for s in self.seats:
            if s.public_player_id == public_player_id:
                return s
        return None

    def alive_count_by_faction(self, faction: Faction) -> int:
        """Return the number of living seats in `faction`."""
        return sum(1 for s in self.seats if s.alive and s.faction == faction)

    def alive_counts_by_faction(self) -> dict[Faction, int]:
        """Return living-seat counts for every faction currently present."""
        counts: dict[Faction, int] = {}
        for seat in self.seats:
            if seat.alive:
                counts[seat.faction] = counts.get(seat.faction, 0) + 1
        return counts


def janitor_clean_shots_remaining(seat: Seat) -> int:
    """Return the deterministic remaining successful cleans for a Janitor seat."""
    if seat.role is not Role.JANITOR:
        return 0
    if seat.janitor_clean_shots_remaining is None:
        return JANITOR_CLEAN_SHOT_CAP
    return max(seat.janitor_clean_shots_remaining, 0)


def framer_frame_shots_remaining(seat: Seat) -> int:
    """Return the deterministic remaining successful frames for a Framer seat."""
    if seat.role is not Role.FRAMER:
        return 0
    if seat.framer_frame_shots_remaining is None:
        return FRAMER_FRAME_SHOT_CAP
    return max(seat.framer_frame_shots_remaining, 0)
