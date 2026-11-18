"""Per-ruleset facts the film needs. One place, so a new ruleset is a one-line change."""

from __future__ import annotations

# Rulesets where the table learns a player's role when they die (flip on death).
_REVEALING = ("mini7_v2",)


def reveals_roles(ruleset_id: str) -> bool:
    """True when eliminations reveal the role to the whole table, not just to the viewer."""
    return ruleset_id.startswith(_REVEALING)
