"""Seat naming: vetted random first-name pool, seeded sampling, casual numbering, model names."""

from __future__ import annotations

import re

import pytest

from padrino.core.seat_names import NAME_MAX_CHARS, resolve_seat_target, validate_seat_names
from padrino.model_names import canonical_model_key, pretty_model_name
from padrino.seat_naming import NAME_POOL, casual_seat_names, random_seat_names

# Lab and model words: banned even inside a longer word, so no name hints at who plays.
LAB_MODEL_WORDS = frozenset(
    {"claude", "sonnet", "opus", "haiku", "fable", "gemini", "gemma", "gpt", "grok", "llama",
     "mistral", "qwen", "deepseek", "muse", "spark", "ember", "minimax", "flash", "luna",
     "anthropic", "openai", "xai", "meta", "google", "alibaba", "cerebras", "zai", "glm"}
)  # fmt: skip

# Mafia role words, deceit and death words: a name must not bias trust in a deception game.
BANNED_WORDS = frozenset(
    {"mafia", "godfather", "goon", "villager", "town", "doctor", "detective", "sheriff", "cop",
     "seer", "oracle", "judge", "healer", "medic", "guardian", "shield", "viper", "shadow",
     "ghost", "phantom", "reaper", "wraith", "liar", "fake", "false", "trick", "sly", "spy",
     "kill", "dead", "death", "doom", "grim", "blood", "traitor", "rogue", "snake", "wolf"}
)  # fmt: skip

SEATS = [f"P{i:02d}" for i in range(1, 11)]


def _syllables(word: str) -> int:
    count = len(re.findall(r"[aeiouy]+", word.lower()))
    if word.lower().endswith("e") and count > 1:
        count -= 1
    return max(count, 1)


def test_pool_is_big_unique_and_has_distinct_three_letter_prefixes() -> None:
    assert len(NAME_POOL) >= 60
    assert len({n.lower() for n in NAME_POOL}) == len(NAME_POOL)
    prefixes = [n.lower()[:3] for n in NAME_POOL]
    assert len(set(prefixes)) == len(prefixes), sorted(
        {p for p in prefixes if prefixes.count(p) > 1}
    )


def test_pool_names_are_one_short_word_of_letters() -> None:
    for name in NAME_POOL:
        assert re.fullmatch(r"[A-Z][a-z]+", name), name
        assert _syllables(name) <= 3, name


def test_pool_has_no_model_lab_role_or_deceit_word_even_as_substring() -> None:
    for name in NAME_POOL:
        lowered = name.lower()
        assert not any(word in lowered for word in LAB_MODEL_WORDS), name
        assert not any(word in lowered for word in BANNED_WORDS), name


def test_pool_names_are_never_shaped_like_a_seat_id() -> None:
    for name in NAME_POOL:
        assert not re.fullmatch(r"p\d+", name, re.IGNORECASE), name
        assert validate_seat_names({"P01": name}, ["P01"]) == {"P01": name}


def test_random_names_are_seeded_unique_and_sound_like_names() -> None:
    names = random_seat_names("seed-1", SEATS[:7])
    assert list(names) == SEATS[:7]
    assert len(set(names.values())) == 7 and set(names.values()) <= set(NAME_POOL)
    assert names == random_seat_names("seed-1", SEATS[:7])
    assert names != random_seat_names("seed-2", SEATS[:7])
    assert not any(re.fullmatch(r"P\d+", n) for n in names.values())
    validate_seat_names(names, SEATS[:7])


def test_random_names_vary_across_seeds() -> None:
    first_seats = {random_seat_names(f"g-{i}", SEATS[:7])["P01"] for i in range(40)}
    assert len(first_seats) > 10


def test_random_names_refuse_more_seats_than_pool() -> None:
    with pytest.raises(ValueError):
        random_seat_names("s", [f"P{i}" for i in range(len(NAME_POOL) + 1)])


def test_casual_numbers_every_copy_of_a_duplicated_model_and_leaves_unique_alone() -> None:
    labels = [
        "Claude Haiku 5.5",
        "Grok 4.7",
        "Claude Haiku 5.5",
        "Claude Haiku 5.5",
        "Grok 4.7",
        "Kit",
    ]
    names = casual_seat_names(SEATS[:6], labels)
    assert names == {
        "P01": "Claude Haiku 5.5 #1",
        "P02": "Grok 4.7 #1",
        "P03": "Claude Haiku 5.5 #2",
        "P04": "Claude Haiku 5.5 #3",
        "P05": "Grok 4.7 #2",
        "P06": "Kit",
    }
    validate_seat_names(names, SEATS[:6])
    assert max(len(n) for n in names.values()) <= NAME_MAX_CHARS


def test_casual_unique_models_keep_plain_names() -> None:
    names = casual_seat_names(["P01", "P02"], ["Claude Haiku 5.5", "Alice"])
    assert names == {"P01": "Claude Haiku 5.5", "P02": "Alice"}


def test_name_targets_resolve_with_spaces_dots_and_hash_case_insensitively() -> None:
    names = {"P01": "Claude Haiku 5.5 #1", "P02": "Claude Haiku 5.5 #2", "P03": "Grok 4.7"}
    assert resolve_seat_target("Claude Haiku 5.5 #2", names) == "P02"
    assert resolve_seat_target("  claude haiku 5.5 #1 ", names) == "P01"
    assert resolve_seat_target("GROK 4.7", names) == "P03"
    assert resolve_seat_target("p02", names) == "P02"
    assert (
        resolve_seat_target("Claude Haiku 5.5", names) == "Claude Haiku 5.5"
    )  # ambiguous: no guess


def test_pretty_model_name_uses_the_shared_display_map_and_prettifier() -> None:
    assert pretty_model_name("cc/claude-sonnet-5-5") == "Claude Sonnet 5.5"
    assert pretty_model_name("cc/claude-haiku-5-5") == "Claude Haiku 5.5"
    assert pretty_model_name("cx/gpt-6-luna") == "GPT-6 Luna"
    assert pretty_model_name("muse/muse-spark-1.3-contributor") == "Muse Spark 1.3"
    assert pretty_model_name("x/foo-bar-2-1") == "Foo Bar 2.1"


def test_canonical_key_is_lab_slash_model_id_lowercase() -> None:
    assert canonical_model_key("gateway", "cc/claude-haiku-5-5") == "anthropic/claude-haiku-5-5"
    assert canonical_model_key("gateway", "minimax/MiniMax-M3") == "minimax/minimax-m3"
    assert canonical_model_key("gateway", "openrouter/Qwen/Qwen-4-Max") == "qwen/qwen-4-max"
    for bad in ("zz/some-model", "bare-model-no-prefix", "openrouter/bare-model"):
        with pytest.raises(ValueError):
            canonical_model_key("gateway", bad)


@pytest.mark.parametrize(
    ("slug", "key"),
    [
        ("clinepass/cline-pass/deepseek-v4.1-flash", "deepseek/deepseek-v4.1-flash"),
        ("clinepass/cline-pass/glm-5.1", "zhipu/glm-5.1"),
        ("clinepass/cline-pass/kimi-k3", "moonshot/kimi-k3"),
        ("clinepass/cline-pass/qwen4-max", "qwen/qwen4-max"),
        ("clinepass/cline-pass/MiniMax-M3.1-Flash", "minimax/minimax-m3.1-flash"),
        ("clinepass/cline-pass/muse-ember-1.0", "meta/muse-ember-1.0"),
        ("muse/muse-ember-1.0", "meta/muse-ember-1.0"),
    ],
)
def test_clinepass_routes_resolve_the_lab_from_the_model_id(slug: str, key: str) -> None:
    assert canonical_model_key("gateway", slug) == key


@pytest.mark.parametrize(
    "slug",
    ["clinepass/cline-pass/llama-5", "clinepass/deepseek-v4.1-flash", "clinepass/cline-pass/"],
)
def test_clinepass_unknown_model_fails_loudly(slug: str) -> None:
    with pytest.raises(ValueError, match="no lab mapping"):
        canonical_model_key("gateway", slug)


def test_deepseek_v41_flash_display_name() -> None:
    assert pretty_model_name("clinepass/cline-pass/deepseek-v4.1-flash") == "DeepSeek V4.1 Flash"
