"""mini7_v2 canonical prompts describe the nomination/trial day and the death flip."""

from __future__ import annotations

import pytest

from padrino.core.enums import RoleFamily
from padrino.llm.prompts import canonical_prompts_by_role, iter_canonical_prompts, load_canonical


def test_every_role_family_has_a_v2_prompt() -> None:
    assert {t.role_family for t in iter_canonical_prompts("mini7_v2")} == set(RoleFamily)
    assert len(canonical_prompts_by_role("mini7_v2")) == 4


@pytest.mark.parametrize("family", list(RoleFamily))
def test_v2_prompt_states_the_rules_accurately(family: RoleFamily) -> None:
    text = load_canonical("mini7_v2", family).system_prompt
    for needle in (
        "DAY_n_NOMINATION",
        "DAY_n_DEFENSE",
        "DAY_n_TRIAL_VOTE",
        "at least 2 nominations",
        "more\n   than half of the eligible voters",
        "`ABSTAIN`\n   counts as not guilty",
        "role\nand faction are revealed to everyone",
        "`GUILTY`",
        "`INNOCENT`",
    ):
        assert needle in text, needle
    assert "Plurality" not in text and "DAY_n_VOTE" not in text


def test_v2_prompts_differ_from_v1() -> None:
    for family in RoleFamily:
        v1 = load_canonical("mini7_v1", family)
        v2 = load_canonical("mini7_v2", family)
        assert v1.system_prompt != v2.system_prompt and v1.prompt_hash != v2.prompt_hash


@pytest.mark.parametrize("family", list(RoleFamily))
def test_v2_prompt_states_simultaneity_thresholds_self_nomination_and_memory(
    family: RoleFamily,
) -> None:
    text = " ".join(load_canonical("mini7_v2", family).system_prompt.split())
    for needle in (
        "nominations are secret until the phase resolves",
        "You cannot nominate yourself",
        "voters // 2 + 1",
        "7 living seats there are 6 voters and 4 GUILTY",
        "6 living -> 5 voters, 3",
        "5 living -> 4 voters, 3",
        "4 living -> 3 voters, 2",
        "3 living -> 2 voters, 2",
        "An illegal `action` is rejected, never repaired",
        "shown back to you, and only you, as `your_private_memory`",
    ):
        assert needle in text, needle


def test_v2_prompt_threshold_table_matches_the_resolver() -> None:
    """The alive-count -> GUILTY-needed table in the prompt is what the resolver enforces."""
    from padrino.core.engine.actions import Action
    from padrino.core.engine.resolvers.trial import resolve_trial_vote
    from padrino.core.engine.state import GameState, Phase, Seat
    from padrino.core.enums import ActionType, Faction, PhaseKind, Role

    for alive, needed in {7: 4, 6: 3, 5: 3, 4: 2, 3: 2}.items():
        seats = tuple(
            Seat(
                public_player_id=f"P0{i + 1}",
                seat_index=i,
                role=Role.VILLAGER,
                faction=Faction.TOWN,
                alive=i < alive,
            )
            for i in range(7)
        )
        state = GameState(
            ruleset_id="mini7_v2",
            game_id="G",
            game_seed="s",
            current_phase=Phase(kind=PhaseKind.DAY_TRIAL_VOTE, day=1, round=0),
            seats=seats,
            day=1,
            accused="P01",
        )
        guilty = Action(type=ActionType.GUILTY)
        voters = [f"P0{i + 1}" for i in range(1, alive)]
        assert resolve_trial_vote(state, "P01", dict.fromkeys(voters[:needed], guilty)).eliminated
        short = resolve_trial_vote(state, "P01", dict.fromkeys(voters[: needed - 1], guilty))
        assert short.eliminated is None
