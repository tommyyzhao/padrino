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

# Status-flat prestige tier: the only allowed second words, each used once.
TECH_NOUNS = frozenset(
    {"engine", "reactor", "dynamo", "turbine", "conduit", "forge", "pylon", "foundry",
     "rotor", "coil", "anvil", "photon", "laser", "plasma", "magnet", "servo", "piston",
     "flywheel", "capacitor", "injector", "rectifier", "spindle", "kernel", "thruster",
     "gyro", "array", "circuit", "vector"}
)  # fmt: skip

BANNED_TOKENS = frozenset(
    {
        # every word in the rejected pool, plus lab and model names
        "vanta", "meridian", "lattice", "node", "relay", "atlas", "harbor", "prism",
        "gantry", "monolith", "beacon", "cascade", "lumen", "sable", "tundra", "helix",
        "basalt", "yarrow", "marrow", "jasper", "kelvin", "iris", "juniper", "echo",
        "oriel", "nova", "delta", "haven", "umbra", "obsidian", "onyx", "eclipse",
        "dusk", "hollow", "corvid", "cinder", "sunder", "mire", "vortex", "hydra",
        "lantern", "lodestar", "quorum", "covenant", "index", "serac", "wicket",
        "orrery", "rivet", "pagoda", "jetty", "brisk", "plinth", "rocket", "ledger",
        "claude", "sonnet", "opus", "haiku", "gemini", "gpt", "grok", "llama",
        "mistral", "qwen", "deepseek", "muse", "spark", "ember", "minimax", "phi",
        "gemma", "anthropic", "openai", "xai", "meta", "luna",
        # zodiac
        "aries", "taurus", "cancer", "leo", "virgo", "libra", "scorpio",
        "sagittarius", "capricorn", "aquarius", "pisces",
        # gendered or role-hinting given names
        "sophia", "lucia", "maria", "anna", "jadeline", "seer", "guardian", "shield",
        "judge", "healer",
        # sacred or religious places: reads as devotional, not neutral
        "shambhala", "kailash", "meru",
        # extremist-esoteric associations
        "thule", "hyperborea",
        # afterlife: reads as death
        "elysium",
        # signals intelligence and status signalling
        "mensa",
        # negative slang ("unhinged") and pandemic/beer connotations
        "crank", "hinge", "corona",
        # mundane or hardware-grimy nouns dropped from the pool
        "socket", "cog", "lever", "buffer", "modem", "cable", "bearing", "ballast",
        "splice", "spool", "truss", "pipeline", "chassis", "gearbox", "manifold",
        "ratchet", "sprocket", "lathe", "solenoid", "torque", "kiln",
    }
)  # fmt: skip


def _tokens(name: str) -> list[str]:
    return [t for t in re.split(r"[^a-z]+", name.lower()) if t]


def _syllables(word: str) -> int:
    groups = re.findall(r"[aeiouy]+", word.lower())
    count = len(groups)
    if word.lower().endswith("e") and count > 1:
        count -= 1
    return max(count, 1)


# Capped by the prestige tech-noun tier (28 nouns, each used once): a 32-name pool
# cannot keep every second word unique. Adding nouns to TECH_NOUNS raises this.
POOL_MINIMUM = 28


def test_pool_has_at_least_minimum_names_and_no_duplicates() -> None:
    pool = load_pool()
    assert len(pool) >= POOL_MINIMUM
    assert len(set(pool)) == len(pool)


def test_pool_words_are_unique_across_the_pool() -> None:
    words = [t for name in load_pool() for t in _tokens(name)]
    assert len(set(words)) == len(words), sorted({w for w in words if words.count(w) > 1})


def test_first_words_have_distinct_three_letter_prefixes() -> None:
    prefixes = [_tokens(name)[0][:3] for name in load_pool()]
    assert len(set(prefixes)) == len(prefixes)


def test_pool_names_are_two_pronounceable_words() -> None:
    for name in load_pool():
        tokens = _tokens(name)
        assert len(tokens) == 2, name
        assert name == name.strip()
        for word in tokens:
            assert _syllables(word) <= 4, (name, word)
            assert not re.search(r"(.)\1\1", word), (name, word)


def test_pool_avoids_banned_words() -> None:
    for name in load_pool():
        assert set(_tokens(name)).isdisjoint(BANNED_TOKENS), name


def test_each_tech_noun_is_used_once() -> None:
    nouns = [t for name in load_pool() for t in _tokens(name) if t in TECH_NOUNS]
    assert len(set(nouns)) == len(nouns), sorted({n for n in nouns if nouns.count(n) > 1})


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
