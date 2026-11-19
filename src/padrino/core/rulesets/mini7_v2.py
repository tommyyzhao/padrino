"""mini7_v2 ruleset: mini7_v1 with standard-Mafia death reveal and a trial day.

Same 7 players, roles, night actions, Doctor and Mafia-tie rules, win
conditions and MAX_DAYS as ``mini7_v1``. Two rule changes:

* every elimination (day trial or night kill) flips the dead player's role and
  faction to all players and spectators (``REVEAL_ROLE_ON_DEATH``);
* the day vote is replaced by NOMINATION -> DEFENSE -> TRIAL_VOTE
  (``DAY_STRUCTURE``): a trial needs a unique top nominee with at least
  ``NOMINATION_THRESHOLD`` nominations, and the accused is eliminated only if
  GUILTY is more than half of the eligible voters (living players minus the
  accused).
"""

from __future__ import annotations

from typing import Final

from padrino.core.enums import RatingContextKind
from padrino.core.rulesets.mini7_v1 import (
    ALT_WIN_CONDITIONS,
    DISCUSSION_ROUNDS_PER_DAY,
    FACTION_MUTATION_ALLOWED,
    KINGMAKING_OBJECTIVE,
    LLM_TIMEOUT_SECONDS,
    MAX_DAYS,
    MEMORY_UPDATE_MAX_CHARS,
    PLAYER_COUNT,
    PRIVATE_MESSAGE_MAX_CHARS,
    PUBLIC_MESSAGE_MAX_CHARS,
    ROLE_COUNTS,
    ROLE_FACTIONS,
    SOLO_FACTIONS,
    TEMPERATURE,
    TOP_P,
    WIN_CONDITIONS,
    faction_for,
    role_family_for,
)

RULESET_ID: Final[str] = "mini7_v2"
RATING_CONTEXT_KIND: Final[RatingContextKind] = RatingContextKind.CANONICAL_TEAM
IS_CANONICAL: Final[bool] = True
RATING_CONTEXT_DISPLAY_LABEL: Final[str] = "Mini 7 v2 canonical team"

DAY_STRUCTURE: Final[str] = "NOMINATION_TRIAL"
REVEAL_ROLE_ON_DEATH: Final[bool] = True
NOMINATION_THRESHOLD: Final[int] = 2
# v2 observations keep the whole public log: a day holds about 55 public events at most
# (3 discussion rounds x 7 messages, nominations, defense, verdicts, tallies, deaths), so
# 1000 never drops anything within MAX_DAYS. v1 keeps its 80-event window.
PUBLIC_TRANSCRIPT_RECENT_MESSAGE_LIMIT: Final[int] = 1000
# The runner gives every seat a seeded first name when the caller supplies none.
AUTO_SEAT_NAMES: Final[bool] = True

__all__ = [
    "ALT_WIN_CONDITIONS",
    "AUTO_SEAT_NAMES",
    "DAY_STRUCTURE",
    "DISCUSSION_ROUNDS_PER_DAY",
    "FACTION_MUTATION_ALLOWED",
    "IS_CANONICAL",
    "KINGMAKING_OBJECTIVE",
    "LLM_TIMEOUT_SECONDS",
    "MAX_DAYS",
    "MEMORY_UPDATE_MAX_CHARS",
    "NOMINATION_THRESHOLD",
    "PLAYER_COUNT",
    "PRIVATE_MESSAGE_MAX_CHARS",
    "PUBLIC_MESSAGE_MAX_CHARS",
    "PUBLIC_TRANSCRIPT_RECENT_MESSAGE_LIMIT",
    "RATING_CONTEXT_DISPLAY_LABEL",
    "RATING_CONTEXT_KIND",
    "REVEAL_ROLE_ON_DEATH",
    "ROLE_COUNTS",
    "ROLE_FACTIONS",
    "RULESET_ID",
    "SOLO_FACTIONS",
    "TEMPERATURE",
    "TOP_P",
    "WIN_CONDITIONS",
    "faction_for",
    "role_family_for",
]
