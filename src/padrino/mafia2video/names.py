"""Persistent reporting names for the cast: slug -> name.

Source of truth is the identity ledger (``padrino.reporting``). Until a game's models have a
ledger entry, ``models.yaml`` may carry a ``reporting_names`` map (model base name -> name). A
model with neither is shown by its model name (``CastMember.name == ""``).
"""

from __future__ import annotations

from typing import Any

from padrino.mafia2video.cast import load_registry
from padrino.mafia2video.source import GameRecord


def _ledger() -> dict[str, str]:
    try:
        from padrino.reporting.names import load_assignments

        return load_assignments()
    except Exception:  # ledger not available (older checkout) or malformed: use the yaml map
        return {}


def reporting_names_for(
    record: GameRecord, registry: dict[str, Any] | None = None
) -> dict[str, str]:
    """model_slug -> reporting name for every seat that has one."""
    reg = registry or load_registry()
    local: dict[str, str] = reg.get("reporting_names") or {}
    ledger = _ledger()
    by_model = {k.rsplit("/", 1)[-1].lower(): v for k, v in ledger.items()}
    out: dict[str, str] = {}
    for s in record.seats:
        base = s.model_slug.rsplit("/", 1)[-1]
        name = by_model.get(base.lower()) or local.get(base)
        if name:
            out[s.model_slug] = name
    return out
