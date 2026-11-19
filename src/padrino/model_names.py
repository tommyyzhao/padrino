"""Model identity helpers shared by the ledger, showcase and mafia2video.

``canonical_model_key`` is the stable ``<lab>/<model id>`` ledger key; ``pretty_model_name``
is the human display name ("Claude Haiku 5.5") used for casual seat names and film cards.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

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

# ``clinepass/cline-pass/<model>`` is one routing prefix for many labs; the model id's own
# prefix names the lab. Same rule as above: an unmatched model id fails, a lab is never guessed.
_CLINEPASS_MODEL_LABS = (
    ("deepseek-", "deepseek"),
    ("glm-", "zhipu"),
    ("kimi-", "moonshot"),
    ("qwen", "qwen"),
    ("minimax-", "minimax"),
    ("muse-", "meta"),
)
_CLINEPASS_PREFIX = "cline-pass/"

# Display names the slug prettifier would get wrong, keyed by the model id after the last "/".
DISPLAY_NAMES: Mapping[str, str] = {
    "gpt-6-luna": "GPT-6 Luna",
    "MiniMax-M3.1-Flash": "MiniMax M3.1 Flash",
    "MiniMax-M3": "MiniMax M3",
    "muse-spark-1.3-contributor": "Muse Spark 1.3",
    "muse-ember-1.0": "Muse Ember 1.0",
    "grok-4.7": "Grok 4.7",
    "deepseek-v4.1-flash": "DeepSeek V4.1 Flash",
    "glm-5.3-flash": "GLM 5.3 Flash",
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
    if routing == "clinepass":
        lowered = model_id.lower()
        inner = lowered.removeprefix(_CLINEPASS_PREFIX)
        clinepass_lab = next(
            (lab for pre, lab in _CLINEPASS_MODEL_LABS if inner.startswith(pre)), None
        )
        if not lowered.startswith(_CLINEPASS_PREFIX) or clinepass_lab is None:
            raise ValueError(
                f"no lab mapping for {provider!r}/{model_name!r}; need cline-pass/<known model>"
            )
        return f"{clinepass_lab}/{inner}"
    lab = _ROUTING_LABS.get(routing)
    if lab is None:
        raise ValueError(f"no lab mapping for {provider!r}/{model_name!r}; add its routing prefix")
    return f"{lab}/{model_id}".lower()


def pretty_model_name(slug: str) -> str:
    """Display name for a gateway slug, e.g. ``cc/claude-sonnet-5-5`` -> ``Claude Sonnet 5.5``."""
    base = slug.rsplit("/", 1)[-1]
    if base in DISPLAY_NAMES:
        return DISPLAY_NAMES[base]
    m = re.match(r"^(.*?)-(\d+)-(\d+)$", base)
    stem, ver = (m.group(1), f"{m.group(2)}.{m.group(3)}") if m else (base, "")
    words = " ".join(w.capitalize() if w.islower() else w for w in stem.split("-"))
    return f"{words} {ver}".strip()


__all__ = ["DISPLAY_NAMES", "canonical_model_key", "pretty_model_name"]
