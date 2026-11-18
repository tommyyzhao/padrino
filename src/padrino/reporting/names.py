"""Deterministic reporting-name proposal from the vetted pool.

The pool lives in ``padrino/reporting_names.yaml``. A proposal hashes the
canonical model key, indexes the pool, and probes forward past taken names.
Persisting the chosen name is the caller's job; once written it is never
re-proposed.
"""

from __future__ import annotations

import hashlib
from collections.abc import Collection, Sequence
from functools import cache
from importlib import resources
from typing import Any

import yaml


@cache
def _document() -> dict[str, Any]:
    text = resources.files("padrino").joinpath("reporting_names.yaml").read_text(encoding="utf-8")
    document: dict[str, Any] = yaml.safe_load(text)
    return document


def load_pool() -> tuple[str, ...]:
    """Return the vetted reporting-name pool in file order."""
    return tuple(str(name) for name in _document()["pool"])


def load_assignments() -> dict[str, str]:
    """Return the committed ``canonical_key -> reporting_name`` map."""
    return {str(k): str(v) for k, v in _document()["assignments"].items()}


# Gateway routing prefix -> lab. Unknown prefixes fail loudly; a lab is never guessed.
_ROUTING_LABS = {
    "cc": "anthropic",
    "cx": "openai",
    "gcli": "xai",
    "minimax": "minimax",
    "muse": "meta",
    "gemini": "google",
    "mistral": "mistral",
    "deepseek": "deepseek",
    "qwen": "qwen",
}


def canonical_model_key(provider: str, model_name: str) -> str:
    """Return the lowercase ``<lab>/<model id>`` key, e.g. ``anthropic/claude-haiku-5-5``."""
    routing, sep, model_id = model_name.partition("/")
    if provider != "gateway" or not sep or not model_id:
        raise ValueError(f"no lab mapping for {provider!r}/{model_name!r}; add its routing prefix")
    if routing == "openrouter":
        # OpenRouter passes ``<lab>/<model>`` through; the first path segment is the lab.
        passthrough_lab, slash, rest = model_id.partition("/")
        if not slash or not rest:
            raise ValueError(f"no lab mapping for {provider!r}/{model_name!r}; need <lab>/<model>")
        return f"{passthrough_lab}/{rest}".lower()
    lab = _ROUTING_LABS.get(routing)
    if lab is None:
        raise ValueError(f"no lab mapping for {provider!r}/{model_name!r}; add its routing prefix")
    return f"{lab}/{model_id}".lower()


def propose_name(key: str, pool: Sequence[str], *, taken: Collection[str]) -> str:
    """Return the first untaken pool name starting at the key's sha256 index."""
    if not pool:
        raise LookupError("reporting-name pool is empty")
    start = int(hashlib.sha256(key.encode("utf-8")).hexdigest(), 16) % len(pool)
    for offset in range(len(pool)):
        candidate = pool[(start + offset) % len(pool)]
        if candidate not in taken:
            return candidate
    raise LookupError(f"reporting-name pool exhausted for {key!r}")
