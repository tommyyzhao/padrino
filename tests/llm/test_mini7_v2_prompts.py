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
