"""Nomination and trial-vote resolvers (mini7_v2)."""

from __future__ import annotations

import pytest

from padrino.core.engine.actions import Action
from padrino.core.engine.resolvers.trial import (
    REASON_BELOW_THRESHOLD,
    REASON_GUILTY_MAJORITY,
    REASON_NO_MAJORITY,
    REASON_NO_NOMINATIONS,
    REASON_NOMINATION_TIE,
    REASON_TRIAL_CALLED,
    resolve_nominations,
    resolve_trial_vote,
)
from padrino.core.engine.state import GameState, Phase, Seat
from padrino.core.enums import ActionType, Faction, PhaseKind, Role

IDS = [f"P0{i}" for i in range(1, 8)]


def _state(dead: tuple[str, ...] = ()) -> GameState:
    seats = tuple(
        Seat(
            public_player_id=pid,
            seat_index=i,
            role=Role.MAFIA_GOON if i < 2 else Role.VILLAGER,
            faction=Faction.MAFIA if i < 2 else Faction.TOWN,
            alive=pid not in dead,
        )
        for i, pid in enumerate(IDS)
    )
    return GameState(
        ruleset_id="mini7_v2",
        game_id="G",
        game_seed="s",
        current_phase=Phase(kind=PhaseKind.DAY_NOMINATION, day=1, round=0),
        seats=seats,
        day=1,
    )


def _nom(target: str | None) -> Action:
    return Action(type=ActionType.NOMINATE, target=target)


def _noms(pairs: dict[str, str]) -> dict[str, Action]:
    return {voter: _nom(target) for voter, target in pairs.items()}


def test_valid_trial_needs_unique_top_with_two_nominations() -> None:
    result = resolve_nominations(_state(), _noms({"P02": "P05", "P03": "P05", "P04": "P06"}), 2)
    assert result.accused == "P05"
    assert result.reason == REASON_TRIAL_CALLED
    assert result.nomination_tally == {"P05": 2, "P06": 1}


def test_single_nomination_is_below_threshold() -> None:
    result = resolve_nominations(_state(), _noms({"P02": "P05"}), 2)
    assert result.accused is None
    assert result.reason == REASON_BELOW_THRESHOLD


def test_tie_at_the_top_means_no_trial_even_above_threshold() -> None:
    pairs = {"P01": "P05", "P02": "P05", "P03": "P06", "P04": "P06"}
    result = resolve_nominations(_state(), _noms(pairs), 2)
    assert result.accused is None
    assert result.reason == REASON_NOMINATION_TIE


def test_no_nominations_and_noop() -> None:
    assert resolve_nominations(_state(), {}, 2).reason == REASON_NO_NOMINATIONS
    noop = {"P01": Action(type=ActionType.NOOP)}
    assert resolve_nominations(_state(), noop, 2).accused is None


def test_invalid_nominations_are_ignored() -> None:
    state = _state(dead=("P07",))
    pairs = {"P01": "P01", "P02": "P07", "P03": "P99", "P04": "P05"}
    result = resolve_nominations(state, _noms(pairs), 2)
    assert result.nomination_tally == {"P05": 1}
    # A dead nominator does not count.
    result = resolve_nominations(state, _noms({"P07": "P05", "P02": "P05"}), 2)
    assert result.nomination_tally == {"P05": 1}


def _verdicts(guilty: int, innocent: int, abstain: int) -> dict[str, Action]:
    voters = [p for p in IDS if p != "P05"]
    assert guilty + innocent + abstain == len(voters)
    kinds = (
        [ActionType.GUILTY] * guilty
        + [ActionType.INNOCENT] * innocent
        + [ActionType.ABSTAIN] * abstain
    )
    return {v: Action(type=k) for v, k in zip(voters, kinds, strict=True)}


@pytest.mark.parametrize(
    ("guilty", "innocent", "abstain", "convicted"),
    [
        (4, 2, 0, True),  # 4 of 6 is more than half
        (4, 0, 2, True),
        (3, 3, 0, False),  # exactly half is not more than half
        (3, 0, 3, False),  # abstain counts as not guilty
        (3, 1, 2, False),
        (6, 0, 0, True),
        (0, 0, 6, False),
    ],
)
def test_conviction_needs_more_than_half_of_eligible_voters(
    guilty: int, innocent: int, abstain: int, convicted: bool
) -> None:
    result = resolve_trial_vote(_state(), "P05", _verdicts(guilty, innocent, abstain))
    assert result.eligible_voters == 6
    assert result.guilty_threshold == 4
    assert (result.guilty, result.innocent, result.abstain) == (guilty, innocent, abstain)
    assert (result.eliminated == "P05") is convicted
    assert result.reason == (REASON_GUILTY_MAJORITY if convicted else REASON_NO_MAJORITY)


def test_threshold_uses_living_voters_minus_accused() -> None:
    state = _state(dead=("P06", "P07"))  # 5 living, 4 eligible, need 3
    verdicts = {p: Action(type=ActionType.GUILTY) for p in ("P01", "P02")}
    result = resolve_trial_vote(state, "P05", verdicts)
    assert (result.eligible_voters, result.guilty_threshold) == (4, 3)
    assert result.eliminated is None
    verdicts["P03"] = Action(type=ActionType.GUILTY)
    assert resolve_trial_vote(state, "P05", verdicts).eliminated == "P05"


def test_missing_and_accused_submissions_do_not_count() -> None:
    verdicts = _verdicts(4, 0, 2)
    verdicts["P05"] = Action(type=ActionType.GUILTY)  # the accused never votes
    del verdicts["P06"]  # a missing verdict is an abstain
    result = resolve_trial_vote(_state(), "P05", verdicts)
    assert (result.guilty, result.abstain) == (4, 2)
