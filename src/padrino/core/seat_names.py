"""In-game display names: validation and target resolution (pure).

A game may carry ``seat_names`` (``{public_player_id: name}``), injected from
outside and recorded in the hashed ``RolesAssigned`` payload. Engine ids stay
``P0N`` everywhere; names only change what a model sees and what it may type as
an action target. The core never generates names (see ``padrino.seat_naming``).
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any, Final

from padrino.core.engine.actions import Action
from padrino.core.engine.state import GameState

NAME_MAX_CHARS: Final[int] = 40
_SEAT_ID_LIKE = re.compile(r"^P\d+$", re.IGNORECASE)


def validate_seat_names(names: Mapping[str, str], seat_ids: Sequence[str]) -> dict[str, str]:
    """Return ``names`` as a plain dict, or raise ``ValueError``.

    Every seat must be named (all-or-nothing), names are 1-40 printable
    characters with no quotes or line breaks, unique ignoring case, and never
    shaped like a seat id (so a target string is never ambiguous).
    """
    if set(names) != set(seat_ids):
        raise ValueError(f"seat_names keys must be exactly {sorted(seat_ids)}")
    seen: set[str] = set()
    for seat_id, name in names.items():
        if not name or name != name.strip() or len(name) > NAME_MAX_CHARS:
            raise ValueError(f"seat_names[{seat_id!r}] must be 1-{NAME_MAX_CHARS} trimmed chars")
        if not name.isprintable() or '"' in name or "\\" in name:
            raise ValueError(f"seat_names[{seat_id!r}] has a forbidden character")
        if _SEAT_ID_LIKE.match(name):
            raise ValueError(f"seat_names[{seat_id!r}] must not look like a seat id")
        folded = name.casefold()
        if folded in seen:
            raise ValueError(f"seat_names[{seat_id!r}] duplicates another name")
        seen.add(folded)
    return dict(names)


def resolve_seat_target(target: str | None, names: Mapping[str, str]) -> str | None:
    """Map an action target given as a seat id or a name to the seat id.

    Ids win; names match ignoring case and surrounding space, whole string, so
    names with spaces, dots and ``#`` ("Claude Haiku 5.5 #2") resolve. Anything
    else is returned unchanged so the normal illegal-target path rejects it.
    """
    if target is None or not names:
        return target
    probe = target.strip()
    if probe.upper() in {sid.upper() for sid in names}:
        return probe.upper()
    folded = probe.casefold()
    for seat_id, name in names.items():
        if name.casefold() == folded:
            return seat_id
    return target


def names_from_state(state: GameState) -> dict[str, str]:
    """Return ``{public_player_id: display_name}`` for a state (empty when unnamed)."""
    return {s.public_player_id: s.display_name for s in state.seats if s.display_name}


def rename_seat_ids(value: Any, names: Mapping[str, str]) -> Any:
    """Return ``value`` with every string equal to a seat id replaced by its name.

    Walks dicts (keys and values), lists and tuples. Only whole-string matches are
    replaced, so free chat text that merely mentions an id is left alone.
    """
    if isinstance(value, str):
        return names.get(value, value)
    if isinstance(value, dict):
        return {rename_seat_ids(k, names): rename_seat_ids(v, names) for k, v in value.items()}
    if isinstance(value, list):
        return [rename_seat_ids(v, names) for v in value]
    if isinstance(value, tuple):
        return tuple(rename_seat_ids(v, names) for v in value)
    return value


def canonicalize_action_target(action: Action, names: Mapping[str, str]) -> Action:
    """Return ``action`` with its target resolved to a seat id (no-op without names)."""
    resolved = resolve_seat_target(action.target, names)
    if resolved == action.target:
        return action
    return action.model_copy(update={"target": resolved})


__all__ = [
    "NAME_MAX_CHARS",
    "canonicalize_action_target",
    "names_from_state",
    "rename_seat_ids",
    "resolve_seat_target",
    "validate_seat_names",
]
