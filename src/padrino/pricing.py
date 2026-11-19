"""Market-rate price table for the spend ledger, frozen from the LiteLLM price map.

Slugs map to LiteLLM price keys through an explicit table; there is no fuzzy matching. A slug
without an entry, or whose key is missing from ``litellm.model_cost``, is priced ``None`` and
flagged ``unpriced``; a price is never guessed. The table is frozen into the batch manifest
under a dated version string, so a report never depends on the live price map.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from importlib.metadata import version as _package_version
from typing import Any

import litellm

# Gateway slug -> LiteLLM ``model_cost`` key. None: no first-party listing, so unpriced.
LITELLM_PRICE_KEYS: Mapping[str, str | None] = {
    "cc/claude-sonnet-5-5": "claude-sonnet-5-5",
    "cc/claude-haiku-5-5": "claude-haiku-5-5",
    "cx/gpt-6-luna": "gpt-6-luna",
    "gcli/grok-4.7": "xai/grok-4.7",
    "minimax/MiniMax-M3.1-Flash": "minimax/MiniMax-M3.1-Flash",
    "muse/muse-ember-1.0": "meta/muse-ember-1.0",
    # LiteLLM lists V4.1 Flash only under third-party hosts at different prices.
    "clinepass/cline-pass/deepseek-v4.1-flash": None,
}


@dataclass(frozen=True)
class PriceEntry:
    litellm_key: str
    input_per_token: float
    output_per_token: float
    cache_read_per_token: float | None


def _entry(key: str | None) -> dict[str, Any] | None:
    if key is None:
        return None
    raw = litellm.model_cost.get(key)
    if (
        not raw
        or raw.get("input_cost_per_token") is None
        or raw.get("output_cost_per_token") is None
    ):
        return None
    return {
        "litellm_key": key,
        "input_per_token": raw["input_cost_per_token"],
        "output_per_token": raw["output_cost_per_token"],
        "cache_read_per_token": raw.get("cache_read_input_token_cost"),
    }


def freeze_price_table(slugs: Sequence[str], today: date) -> dict[str, Any]:
    """Frozen ``{version, entries}``; entries are ``None`` for unpriced slugs."""
    entries = {slug: _entry(LITELLM_PRICE_KEYS.get(slug)) for slug in sorted(set(slugs))}
    digest = hashlib.sha256(
        json.dumps(entries, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()[:12]
    return {
        "version": f"litellm-{_package_version('litellm')}+{digest}@{today.isoformat()}",
        "entries": entries,
    }


def price_entry(table: Mapping[str, Any], slug: str) -> PriceEntry | None:
    raw = table.get("entries", {}).get(slug)
    return None if raw is None else PriceEntry(**raw)


def call_cost_usd(
    entry: PriceEntry | None,
    input_tokens: int | None,
    output_tokens: int | None,
    cached_tokens: int | None,
) -> float | None:
    """Market cost of one call; None without a price or without token counts.

    ``input_tokens`` includes cached tokens (OpenAI convention); a missing cache price bills
    them at the input price, which can only overstate.
    """
    if entry is None or input_tokens is None or output_tokens is None:
        return None
    cached = min(cached_tokens or 0, input_tokens)
    cache_price = (
        entry.cache_read_per_token
        if entry.cache_read_per_token is not None
        else entry.input_per_token
    )
    return (
        (input_tokens - cached) * entry.input_per_token
        + cached * cache_price
        + output_tokens * entry.output_per_token
    )


__all__ = [
    "LITELLM_PRICE_KEYS",
    "PriceEntry",
    "call_cost_usd",
    "freeze_price_table",
    "price_entry",
]
