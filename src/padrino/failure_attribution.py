"""Failure attribution for non-completed showcase games.

A failed game is charged to the model only when the model caused it (a refusal, parse
failures that survived the re-ask, an illegal-action loop). Provider, gateway, timeout and
rejected-parameter failures are infrastructure and are excluded from model comparisons. When
the evidence fits neither, the class is ``unknown``; it is never guessed.

``classify_failure`` is pure over the failing seat's trailing call rows; ``attribute_failure``
loads that evidence from the DB. Impure ops module; pure-core never imports it.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from padrino.db.models import GameEvent, LlmCall
from padrino.runner.tick import error_kind_vocabulary

FAILURE_CLASS_MODEL = "model"
FAILURE_CLASS_INFRASTRUCTURE = "infrastructure"
FAILURE_CLASS_UNKNOWN = "unknown"

# Rows examined: the seat-failure breaker trips after 3 logical calls of up to 3 attempts each.
TRAILING_ROWS = 9
ILLEGAL_LOOP_LENGTH = 3
_PARSE_STATUSES = frozenset({"invalid_json", "schema_violation"})
_PROVIDER_STATUSES = frozenset({"provider_error", "primary_failed", "exhausted", "both_failed"})
_REFUSAL_ERROR_KIND = "ContentPolicyViolationError"
_REFUSAL_FINISH_REASON = "content_filter"


@dataclass(frozen=True)
class CallEvidence:
    """The bits of one ``llm_calls`` row that attribution reads."""

    status: str
    error_kind: str | None = None
    finish_reason: str | None = None


@dataclass(frozen=True)
class Attribution:
    failure_class: str
    failure_seat: str | None
    detail: str


def classify_failure(
    *,
    error_kind: str | None,
    seat: str | None,
    calls: Sequence[CallEvidence],
    illegal_run: int = 0,
) -> Attribution:
    """Classify one failed game from its ``last_error_kind`` and the failing seat's evidence.

    ``calls`` are the seat's rows in call order; ``illegal_run`` is its trailing run of
    ``ILLEGAL_ACTION`` rejections.
    """
    if error_kind is not None and error_kind.startswith("param_rejected"):
        return Attribution(FAILURE_CLASS_INFRASTRUCTURE, seat, "param_rejected")
    if seat is None:
        return Attribution(FAILURE_CLASS_UNKNOWN, None, "no_failing_seat")
    tail = list(calls)[-TRAILING_ROWS:]
    if any(
        c.finish_reason == _REFUSAL_FINISH_REASON or c.error_kind == _REFUSAL_ERROR_KIND
        for c in tail
    ):
        return Attribution(FAILURE_CLASS_MODEL, seat, "refusal")
    if illegal_run >= ILLEGAL_LOOP_LENGTH:
        return Attribution(FAILURE_CLASS_MODEL, seat, "illegal_action_loop")
    last = tail[-1] if tail else None
    if last is not None and last.status in _PARSE_STATUSES:
        return Attribution(FAILURE_CLASS_MODEL, seat, "parse_failures_past_reask")
    if error_kind == "seat_unresponsive" and last is not None and last.status in _PROVIDER_STATUSES:
        raw = next((c.error_kind for c in reversed(tail) if c.error_kind), None)
        kind = error_kind_vocabulary(raw or "Unknown").lower()
        return Attribution(FAILURE_CLASS_INFRASTRUCTURE, seat, f"provider_{kind}")
    return Attribution(FAILURE_CLASS_UNKNOWN, seat, error_kind or "unclassified")


async def attribute_failure(
    session: AsyncSession, game_id: uuid.UUID, *, error_kind: str | None, seat: str | None
) -> Attribution:
    """Load the failing seat's evidence from the DB and classify."""
    calls: list[CallEvidence] = []
    illegal_run = 0
    if seat is not None:
        rows = (
            await session.execute(
                select(LlmCall.status, LlmCall.error_kind, LlmCall.finish_reason)
                .where(LlmCall.game_id == game_id, LlmCall.public_player_id == seat)
                .order_by(LlmCall.created_at, LlmCall.id)
            )
        ).all()
        calls = [CallEvidence(status, kind, finish) for status, kind, finish in rows]
        events = (
            await session.execute(
                select(GameEvent.event_type, GameEvent.payload)
                .where(GameEvent.game_id == game_id, GameEvent.actor_player_id == seat)
                .order_by(GameEvent.sequence.desc())
            )
        ).all()
        for event_type, payload in events:
            if event_type != "OutputInvalid" or payload.get("reason") != "ILLEGAL_ACTION":
                break
            illegal_run += 1
    return classify_failure(error_kind=error_kind, seat=seat, calls=calls, illegal_run=illegal_run)


__all__ = [
    "FAILURE_CLASS_INFRASTRUCTURE",
    "FAILURE_CLASS_MODEL",
    "FAILURE_CLASS_UNKNOWN",
    "Attribution",
    "CallEvidence",
    "attribute_failure",
    "classify_failure",
]
