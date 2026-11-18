"""Role-balanced showcase seating: each model's role counts stay even across a batch."""

from __future__ import annotations

import json
from collections import Counter

import pytest

from padrino.core.engine.role_assignment import assign_roles
from padrino.core.rulesets import mini7_v1
from padrino.showcase import balanced_seating, build_batch_plan, run_metadata

SLUGS = [f"gateway/model-{i}" for i in range(7)]
SEEDS = [f"batch-{i}" for i in range(7)]


def test_full_cycle_gives_every_model_every_role_equally() -> None:
    # Seven games over seven models: every (model, role) count must match across models.
    plans = balanced_seating(SLUGS, SEEDS, mini7_v1)
    tally: Counter[tuple[str, str]] = Counter()
    for seed, plan in zip(SEEDS, plans, strict=True):
        roles = {seat.public_player_id: seat.role.value for seat in assign_roles(seed, mini7_v1)}
        for seat_id, slug in plan.items():
            tally[(slug, roles[seat_id])] += 1
    for role in {role for _, role in tally}:
        counts = [tally[(slug, role)] for slug in SLUGS]
        assert max(counts) == min(counts), f"{role}: {counts}"


def test_plan_is_a_permutation_and_deterministic() -> None:
    first = balanced_seating(SLUGS, SEEDS, mini7_v1)
    assert first == balanced_seating(SLUGS, SEEDS, mini7_v1)
    for plan in first:
        assert len(plan) == 7
        assert sorted(plan.values()) == sorted(SLUGS)


def test_batch_plan_rejects_duplicate_model() -> None:
    dup = ["gateway/a", "gateway/a", *SLUGS[2:]]
    with pytest.raises(ValueError, match="Duplicate models"):
        build_batch_plan(dup, games=2, ruleset_id="mini7_v1", seed_prefix="b001")


def test_batch_plan_rejects_unknown_ruleset_and_wrong_count() -> None:
    with pytest.raises(ValueError, match="Unknown ruleset_id"):
        build_batch_plan(SLUGS, games=2, ruleset_id="nope", seed_prefix="b001")
    with pytest.raises(ValueError, match="requires exactly 7"):
        build_batch_plan(SLUGS[:6], games=2, ruleset_id="mini7_v1", seed_prefix="b001")


def test_batch_plan_shape_and_imbalance_bound() -> None:
    plan = build_batch_plan(SLUGS, games=14, ruleset_id="mini7_v1", seed_prefix="b001")
    assert plan["games"][0]["seed"] == "b001-g01"
    assert [g["index"] for g in plan["games"]] == list(range(14))
    tally: Counter[tuple[str, str]] = Counter()
    for game in plan["games"]:
        assert sorted(game["seats"]) == sorted(SLUGS)
        roles = {
            seat.public_player_id: seat.role.value for seat in assign_roles(game["seed"], mini7_v1)
        }
        for index, slug in enumerate(game["seats"]):
            tally[(slug, roles[f"P{index + 1:02d}"])] += 1
    for role in {role for _, role in tally}:
        counts = [tally[(slug, role)] for slug in SLUGS]
        assert max(counts) - min(counts) <= 1, f"{role}: {counts}"


def test_run_metadata_strips_credentials_and_path() -> None:
    meta = run_metadata("http://user:secret@127.0.0.1:4000/v1?k=1")
    assert meta["gateway_base_host"] == "127.0.0.1"
    assert "secret" not in json.dumps(meta)
    assert set(meta) == {"git_sha", "git_dirty", "gateway_base_host", "gateway_headers"}
    assert meta["gateway_headers"] == {"x-9router-token-saver": "off"}
