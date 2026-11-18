"""Reporting-name pool vetting, deterministic proposal, and committed assignments."""

from __future__ import annotations

import re

import pytest

from padrino.reporting.names import (
    canonical_model_key,
    load_assignments,
    load_pool,
    propose_name,
)

# Lab and model words: banned even inside a longer word, so no name hints at who plays.
LAB_MODEL_WORDS = frozenset(
    {"claude", "sonnet", "opus", "haiku", "fable", "gemini", "gemma", "gpt", "grok", "llama",
     "mistral", "qwen", "deepseek", "muse", "spark", "ember", "minimax", "flash", "luna",
     "anthropic", "openai", "xai", "meta", "google", "alibaba"}
)  # fmt: skip

BANNED_WORDS = frozenset(
    {
        # zodiac
        "aries", "taurus", "cancer", "leo", "virgo", "libra", "scorpio",
        "sagittarius", "capricorn", "aquarius", "pisces",
        # Mafia role hints: protect, investigate, judge
        "guardian", "shield", "bastion", "sentinel", "seer", "oracle", "judge", "healer",
        "medic", "doctor", "detective", "sheriff", "inspector", "tracer", "watchman",
        # deceit, death and crime: these would bias trust in a deception game
        "viper", "shadow", "ghost", "phantom", "reaper", "wraith", "specter", "mirage",
        "assassin", "corsair", "fencer", "blackjack", "candid", "outlaw", "bandit",
        # deities and weapons
        "vulcan", "valkyrie", "hercules", "rapier", "sabre", "javelin", "stiletto",
    }
)  # fmt: skip


def _syllables(word: str) -> int:
    groups = re.findall(r"[aeiouy]+", word.lower())
    count = len(groups)
    if word.lower().endswith("e") and count > 1:
        count -= 1
    return max(count, 1)


POOL_MINIMUM = 30


def test_pool_has_at_least_minimum_names_and_no_duplicates() -> None:
    pool = load_pool()
    assert len(pool) >= POOL_MINIMUM
    assert len({n.lower() for n in pool}) == len(pool)


def test_names_have_distinct_three_letter_prefixes() -> None:
    prefixes = [name.lower()[:3] for name in load_pool()]
    assert len(set(prefixes)) == len(prefixes), sorted(
        {p for p in prefixes if prefixes.count(p) > 1}
    )


def test_pool_names_are_one_short_callsign_word() -> None:
    for name in load_pool():
        assert re.fullmatch(r"[A-Z][a-z]+", name), name
        assert _syllables(name) <= 3, name


def test_pool_avoids_banned_words() -> None:
    for name in load_pool():
        lowered = name.lower()
        assert lowered not in BANNED_WORDS, name
        assert not any(word in lowered for word in LAB_MODEL_WORDS), name


def test_committed_assignments_are_drawn_from_pool() -> None:
    pool = set(load_pool())
    assignments = load_assignments()
    assert assignments, "no committed assignments"
    assert set(assignments.values()) <= pool
    assert len(set(assignments.values())) == len(assignments)


def test_canonical_key_is_lab_slash_model_id_lowercase() -> None:
    assert canonical_model_key("gateway", "cc/claude-haiku-5-5") == "anthropic/claude-haiku-5-5"
    assert canonical_model_key("gateway", "cx/gpt-6-luna") == "openai/gpt-6-luna"
    assert canonical_model_key("gateway", "gcli/grok-4.7") == "xai/grok-4.7"
    assert canonical_model_key("gateway", "muse/muse-spark-1.3-contributor") == (
        "meta/muse-spark-1.3-contributor"
    )
    assert canonical_model_key("gateway", "minimax/MiniMax-M3") == "minimax/minimax-m3"
    assert canonical_model_key("gateway", "gemini/gemini-3.8-flash") == "google/gemini-3.8-flash"
    assert canonical_model_key("gateway", "mistral/mistral-large-3") == "mistral/mistral-large-3"
    assert canonical_model_key("gateway", "deepseek/deepseek-v4") == "deepseek/deepseek-v4"
    assert canonical_model_key("gateway", "qwen/qwen-4-max") == "qwen/qwen-4-max"


def test_openrouter_passes_first_path_segment_through_as_lab() -> None:
    assert canonical_model_key("gateway", "openrouter/Qwen/Qwen-4-Max") == "qwen/qwen-4-max"
    assert canonical_model_key("gateway", "openrouter/anthropic/claude-opus-5-5") == (
        "anthropic/claude-opus-5-5"
    )


def test_openrouter_without_lab_and_model_fails_loudly() -> None:
    for bad in ("openrouter/bare-model", "openrouter/"):
        with pytest.raises(ValueError, match="openrouter"):
            canonical_model_key("gateway", bad)


def test_unknown_routing_prefix_fails_loudly() -> None:
    with pytest.raises(ValueError):
        canonical_model_key("gateway", "zz/some-model")
    with pytest.raises(ValueError):
        canonical_model_key("gateway", "bare-model-no-prefix")


def test_committed_assignment_keys_are_lab_slash_model_id() -> None:
    labs = {"anthropic", "openai", "xai", "minimax", "meta"}
    for key in load_assignments():
        lab, _, model_id = key.partition("/")
        assert lab in labs and model_id and key == key.lower(), key


def test_proposal_is_deterministic() -> None:
    pool = load_pool()
    key = canonical_model_key("gateway", "cc/claude-haiku-5-5")
    assert propose_name(key, pool, taken=frozenset()) == propose_name(key, pool, taken=frozenset())


def test_proposal_is_in_pool() -> None:
    pool = load_pool()
    key = canonical_model_key("gateway", "minimax/MiniMax-M3")
    assert propose_name(key, pool, taken=frozenset()) in pool


def test_collision_probes_to_a_different_name() -> None:
    pool = load_pool()
    first = canonical_model_key("gateway", "cc/claude-haiku-5-5")
    taken_name = propose_name(first, pool, taken=frozenset())
    second = propose_name(first, pool, taken=frozenset({taken_name}))
    assert second != taken_name
    assert second in pool


def test_pool_exhaustion_raises() -> None:
    with pytest.raises(LookupError):
        propose_name("gateway/x", ("Only Name",), taken=frozenset({"Only Name"}))
