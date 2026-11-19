"""In-game display names: validation, target resolution, rendering, byte stability."""

from __future__ import annotations

import json

import pytest

from padrino.core.engine.actions import Action
from padrino.core.enums import ActionType
from padrino.core.seat_names import (
    NAME_MAX_CHARS,
    canonicalize_action_target,
    rename_seat_ids,
    resolve_seat_target,
    validate_seat_names,
)

IDS = [f"P0{i}" for i in range(1, 8)]
NAMES = dict(zip(IDS, ["Ann", "Bob", "Cy", "Dee", "Eli", "Flo", "Gus"], strict=True))


def test_valid_names_pass_through() -> None:
    assert validate_seat_names(NAMES, IDS) == NAMES


@pytest.mark.parametrize(
    "bad",
    [
        {**NAMES, "P07": "ann"},  # duplicate ignoring case
        {**NAMES, "P07": "P05"},  # looks like a seat id
        {**NAMES, "P07": "p9"},
        {**NAMES, "P07": ""},
        {**NAMES, "P07": " Gus"},
        {**NAMES, "P07": "x" * (NAME_MAX_CHARS + 1)},
        {**NAMES, "P07": 'Gu"s'},
        {**NAMES, "P07": "Gu\ns"},
    ],
)
def test_bad_names_are_rejected(bad: dict[str, str]) -> None:
    with pytest.raises(ValueError, match="seat_names"):
        validate_seat_names(bad, IDS)


def test_names_must_cover_exactly_the_seats() -> None:
    partial = {k: v for k, v in NAMES.items() if k != "P07"}
    with pytest.raises(ValueError, match="seat_names"):
        validate_seat_names(partial, IDS)
    with pytest.raises(ValueError, match="seat_names"):
        validate_seat_names({**NAMES, "P08": "Hal"}, IDS)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("Cy", "P03"), ("cy", "P03"), (" Cy ", "P03"), ("P03", "P03"), ("p03", "P03"), ("Zed", "Zed")],
)
def test_target_by_name_or_id_resolves_to_the_same_seat(raw: str, expected: str) -> None:
    assert resolve_seat_target(raw, NAMES) == expected


def test_no_names_leaves_targets_untouched() -> None:
    assert resolve_seat_target("Cy", {}) == "Cy"
    assert resolve_seat_target(None, NAMES) is None
    action = Action(type=ActionType.VOTE, target="Cy")
    assert canonicalize_action_target(action, {}) is action
    assert canonicalize_action_target(action, NAMES).target == "P03"


def test_rename_replaces_whole_strings_only() -> None:
    value = {"P01": ["P02", {"text": "I think P02 did it"}], "n": 3}
    assert rename_seat_ids(value, NAMES) == {
        "Ann": ["Bob", {"text": "I think P02 did it"}],
        "n": 3,
    }


def test_rename_output_is_valid_json() -> None:
    assert json.loads(json.dumps(rename_seat_ids({"P01": "P02"}, NAMES))) == {"Ann": "Bob"}
