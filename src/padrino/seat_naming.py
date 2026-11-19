"""In-game seat names: seeded random first names (benchmark) and model names (casual).

Impure-side helpers (the core never generates names). Ranked and benchmark games get
per-game names that sound like people and carry no model, lab or role hint; casual games
show each seat's model display name, numbering every copy of a duplicated model.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from typing import Final

from padrino.core.engine.rng import SeededRng

# Unisex given names: no gender cue, no lab/model/role/deceit word, distinct first 3 letters
# (a model abbreviating a name stays unambiguous). Vetted in tests/test_seat_naming.py.
NAME_POOL: Final[tuple[str, ...]] = (
    "Alex", "Ash", "Aubrey", "Avery", "Bailey", "Blake", "Briar", "Cameron", "Casey",
    "Charlie", "Corey", "Dakota", "Dana", "Devon", "Drew", "Eden", "Ellis", "Emerson",
    "Finley", "Frankie", "Gale", "Gray", "Harper", "Hayden", "Hollis", "Indigo", "Jamie",
    "Jay", "Jesse", "Jordan", "Jules", "Kai", "Kelly", "Kendall", "Kit", "Lane", "Lee",
    "Lennox", "Lindsay", "Logan", "Mackenzie", "Marlow", "Max", "Mika", "Morgan", "Nico",
    "Noel", "Oakley", "Ollie", "Parker", "Pat", "Peyton", "Phoenix", "Quinn", "Reese",
    "Remy", "Riley", "Robin", "Rory", "Rowan", "Sage", "Sam", "Sawyer", "Shay", "Sidney",
    "Skyler", "Sloane", "Tanner", "Tatum", "Taylor", "Teagan", "Toby", "Val", "Winter",
    "Wren", "Yael", "Zane",
)  # fmt: skip


def random_seat_names(game_seed: str, seat_ids: Sequence[str]) -> dict[str, str]:
    """Return ``{seat_id: first name}``, sampled without replacement from the game seed."""
    if len(seat_ids) > len(NAME_POOL):
        raise ValueError(f"need {len(seat_ids)} names, pool has {len(NAME_POOL)}")
    picked = SeededRng(f"seat-names:{game_seed}").shuffle(list(NAME_POOL))
    return dict(zip(seat_ids, picked, strict=False))


def casual_seat_names(seat_ids: Sequence[str], labels: Sequence[str]) -> dict[str, str]:
    """Return ``{seat_id: label}``; every copy of a repeated label gets ``#1``, ``#2``, ...

    A label that appears once stays unnumbered. ``labels`` are model display names or
    human usernames, in seat order.
    """
    totals = Counter(labels)
    seen: Counter[str] = Counter()
    names: dict[str, str] = {}
    for seat_id, label in zip(seat_ids, labels, strict=True):
        seen[label] += 1
        names[seat_id] = f"{label} #{seen[label]}" if totals[label] > 1 else label
    return names


__all__ = ["NAME_POOL", "casual_seat_names", "random_seat_names"]
