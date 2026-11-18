"""Async tick barrier with hard timeout.

`run_tick` builds an :class:`~padrino.core.observations.Observation` for every
eligible seat, dispatches each through the supplied
:class:`~padrino.llm.adapter.LlmAdapter` concurrently under a per-call
``asyncio.wait_for`` timeout, and returns the validated (or coerced)
:class:`~padrino.core.agents.contract.AgentResponse` for each seat once every
call has either completed or timed out — never earlier.

Failures are recorded into the supplied ``event_log`` in seat-order after the
gather completes:

* timeout or provider error → :class:`~padrino.core.engine.events.ActionTimedOut`
  with ``reason`` ``TIMEOUT`` / ``PROVIDER_ERROR`` (a fixed vocabulary; provider and
  model diagnostics stay in ``llm_calls``, never in the log)
* parse / schema failure → :class:`~padrino.core.engine.events.OutputInvalid`

For each failing seat the returned mapping carries the coerced safe-action
response (see :mod:`padrino.core.agents.coercion`). The mapping is a
:class:`TickResponses`, which also names the seats whose coercion was the provider's
fault so the game loop can trip its per-seat circuit breaker.

When ``ranked=True`` the observation is screened through
:func:`~padrino.core.observation_privacy.assert_ranked_observation_safe`
*before* it leaves the runner — a guard violation aborts the tick because it
signals an engine-side bug, not an adversarial agent.

Impure runner module; pure-core code does not import it.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import structlog

from padrino.core.agents.coercion import coerce_response_failure, coerce_to_safe_action
from padrino.core.agents.contract import AgentResponse, ResponseError
from padrino.core.engine.actions import Action
from padrino.core.engine.event_log import EventLog
from padrino.core.engine.legal_actions import action_requires_target, legal_actions_for
from padrino.core.engine.state import GameState, Seat
from padrino.core.enums import ActionType
from padrino.core.observation_privacy import assert_ranked_observation_safe
from padrino.core.observations import Ruleset, build_observation, format_phase_id
from padrino.core.seat_names import canonicalize_action_target, names_from_state
from padrino.llm.adapter import LlmAdapter, ProviderNoContestError
from padrino.observability.events import (
    EVENT_LLM_CALL_COMPLETED,
    EVENT_LLM_CALL_EXHAUSTED,
    EVENT_LLM_CALL_STARTED,
    EVENT_LLM_CALL_TIMEOUT,
)
from padrino.observability.metrics import record_invalid_action

_REASON_TIMEOUT = "TIMEOUT"
_REASON_PROVIDER_ERROR = "PROVIDER_ERROR"
_REASON_PROVIDER_UNFUNDED = "provider_unfunded"
_REASON_ILLEGAL_ACTION = "ILLEGAL_ACTION"
# A provider that rejects a sampling parameter (e.g. ``param_rejected:temperature``) is a
# config error, not a flaky seat: coercing to NOOP would silently corrupt the run.
_PARAM_REJECTED_PREFIX = "param_rejected:"
_logger = structlog.get_logger("padrino.llm")


_ERROR_KIND_BY_CLASS: dict[str, str] = {
    "Timeout": "TIMEOUT",
    "TimeoutError": "TIMEOUT",
    "APITimeoutError": "TIMEOUT",
    "CancelledError": "TIMEOUT",
    "RateLimitError": "RATE_LIMITED",
    "ServiceUnavailableError": "UNAVAILABLE",
    "BadGatewayError": "UNAVAILABLE",
    "InternalServerError": "UNAVAILABLE",
    "APIConnectionError": "CONNECTION",
    "ConnectionError": "CONNECTION",
    "AuthenticationError": "AUTH",
    "PermissionDeniedError": "AUTH",
    "NotFoundError": "NOT_FOUND",
    "BadRequestError": "BAD_REQUEST",
    "UnprocessableEntityError": "BAD_REQUEST",
    "ContextWindowExceededError": "BAD_REQUEST",
    "ContentPolicyViolationError": "BAD_REQUEST",
}


def error_kind_vocabulary(raw_class_name: str) -> str:
    """Map a raw exception class name to the fixed, provider-neutral event vocabulary.

    The raw class stays in ``llm_calls``; the hash-chained log and exports only carry
    ``TIMEOUT`` / ``RATE_LIMITED`` / ``UNAVAILABLE`` / ``CONNECTION`` / ``AUTH`` /
    ``NOT_FOUND`` / ``BAD_REQUEST`` / ``OTHER``.
    """
    return _ERROR_KIND_BY_CLASS.get(raw_class_name, "OTHER")


class TickResponses(dict[str, AgentResponse]):
    """Seat id -> response, plus which seats were coerced because the provider failed.

    ``provider_failures`` maps a seat to ``TIMEOUT`` / ``PROVIDER_ERROR``; seats whose reply
    failed to parse, was truncated, or was illegal are not listed.
    """

    provider_failures: dict[str, str]

    def __init__(
        self, responses: Mapping[str, AgentResponse], provider_failures: Mapping[str, str]
    ) -> None:
        super().__init__(responses)
        self.provider_failures = dict(provider_failures)


@dataclass(frozen=True, slots=True)
class _SeatOutcome:
    seat_id: str
    response: AgentResponse
    failure_event: dict[str, Any] | None
    provider_failure: str | None = None
    fatal_reason: str | None = None


async def run_tick(
    state: GameState,
    event_log: EventLog,
    eligible_seats: Sequence[Seat],
    adapter: LlmAdapter,
    timeout_s: float,
    ruleset: Ruleset,
    *,
    ranked: bool = False,
    private_memories: Mapping[str, str] | None = None,
) -> TickResponses:
    """Dispatch one observation per eligible seat and collect coerced responses.

    Returns a mapping from ``public_player_id`` to the validated (or coerced)
    :class:`AgentResponse`. Side effect: failure events (``ActionTimedOut``,
    ``OutputInvalid``) are appended to ``event_log`` in seat order after every
    call has settled.
    """

    phase_id = format_phase_id(state.current_phase)
    memories: Mapping[str, str] = private_memories or {}

    tasks = [
        asyncio.create_task(
            _call_one_seat(
                state=state,
                event_log=event_log,
                seat=seat,
                adapter=adapter,
                timeout_s=timeout_s,
                ruleset=ruleset,
                ranked=ranked,
                private_memory=memories.get(seat.public_player_id, ""),
                phase_id=phase_id,
            )
        )
        for seat in eligible_seats
    ]
    outcomes = await asyncio.gather(*tasks)

    for outcome in outcomes:
        if outcome.fatal_reason is not None:
            raise ProviderNoContestError(reason=outcome.fatal_reason, seat=outcome.seat_id)

    final: dict[str, AgentResponse] = {}
    provider_failures: dict[str, str] = {}
    for outcome in outcomes:
        if outcome.failure_event is not None:
            body = dict(outcome.failure_event)
            body["sequence"] = len(event_log.events)
            event_log.append(body)
        final[outcome.seat_id] = outcome.response
        if outcome.provider_failure is not None:
            provider_failures[outcome.seat_id] = outcome.provider_failure
    return TickResponses(final, provider_failures)


async def _call_one_seat(
    *,
    state: GameState,
    event_log: EventLog,
    seat: Seat,
    adapter: LlmAdapter,
    timeout_s: float,
    ruleset: Ruleset,
    ranked: bool,
    private_memory: str,
    phase_id: str,
) -> _SeatOutcome:
    observation = build_observation(state, seat, event_log, ruleset, private_memory)
    if ranked:
        assert_ranked_observation_safe(observation)

    expected = _expected_action_type(state, seat)

    llm_call_id = uuid.uuid4().hex
    tokens = structlog.contextvars.bind_contextvars(
        llm_call_id=llm_call_id,
        seat=seat.public_player_id,
    )
    try:
        _logger.info(EVENT_LLM_CALL_STARTED, phase=phase_id)
        try:
            result = await asyncio.wait_for(adapter.complete(observation), timeout=timeout_s)
        except TimeoutError:
            _logger.info(EVENT_LLM_CALL_TIMEOUT, phase=phase_id, timeout_s=timeout_s)
            defaulted = coerce_to_safe_action(state.current_phase, _REASON_TIMEOUT).type.value
            return _build_failure_outcome(
                state=state,
                seat=seat,
                phase_id=phase_id,
                reason=_REASON_TIMEOUT,
                event_type="ActionTimedOut",
                payload={
                    "expected_action_type": expected,
                    "defaulted_to": defaulted,
                    "reason": _REASON_TIMEOUT,
                },
                provider_failure=_REASON_TIMEOUT,
            )

        _logger.info(
            EVENT_LLM_CALL_COMPLETED,
            phase=phase_id,
            status=result.status,
            latency_ms=result.latency_ms,
        )

        if result.status == "exhausted" or result.failure_reason is not None:
            failure = result.failure
            fatal = str(result.failure_reason or "")
            if fatal.startswith(_PARAM_REJECTED_PREFIX):
                return _SeatOutcome(
                    seat_id=seat.public_player_id,
                    response=coerce_response_failure(state.current_phase, fatal),
                    failure_event=None,
                    fatal_reason=fatal,
                )
            unfunded = result.error == _REASON_PROVIDER_UNFUNDED
            reason = (
                _REASON_PROVIDER_UNFUNDED
                if unfunded
                else (result.failure_reason or _REASON_PROVIDER_ERROR)
            )
            raw_error_kind = failure.error_kind if failure is not None else "Unknown"
            error_kind = error_kind_vocabulary(raw_error_kind)
            attempts_made = failure.attempts if failure is not None else 0
            _logger.info(
                EVENT_LLM_CALL_EXHAUSTED,
                phase=phase_id,
                reason=reason,
                error_kind=raw_error_kind,
                attempts=attempts_made,
            )
            # The payload carries only fixed vocabularies for reason and error kind (never
            # the raw exception class): provider/model diagnostics stay in ``llm_calls`` so
            # no log consumer can learn which model a seat runs.
            return _build_failure_outcome(
                state=state,
                seat=seat,
                phase_id=phase_id,
                reason=reason,
                event_type="ActionTimedOut",
                payload={
                    "expected_action_type": expected,
                    "defaulted_to": coerce_to_safe_action(state.current_phase, reason).type.value,
                    "reason": reason,
                    "error_kind": error_kind,
                    "attempts": attempts_made,
                },
                provider_failure=None if unfunded else reason,
            )

        parsed = result.parsed_response
        if isinstance(parsed, ResponseError):
            return _build_failure_outcome(
                state=state,
                seat=seat,
                phase_id=phase_id,
                reason=parsed.reason,
                event_type="OutputInvalid",
                payload={
                    "reason": parsed.reason,
                    "validation_errors": (parsed.details,) if parsed.details else (),
                },
                # Truncation (finish_reason=length) is an output problem, not an
                # unresponsive seat: visible as OutputInvalid, never fed to the breaker.
            )

        # A named game lets a model answer with a name or a seat id; the engine
        # only ever sees the id.
        names = names_from_state(state)
        if names:
            parsed = parsed.model_copy(
                update={"action": canonicalize_action_target(parsed.action, names)}
            )

        illegal_reason = _illegal_action_reason(state, seat, parsed.action, phase_id)
        if illegal_reason is not None:
            return _build_failure_outcome(
                state=state,
                seat=seat,
                phase_id=phase_id,
                reason=_REASON_ILLEGAL_ACTION,
                event_type="OutputInvalid",
                payload={
                    "reason": _REASON_ILLEGAL_ACTION,
                    "validation_errors": (illegal_reason,),
                },
            )

        return _SeatOutcome(seat_id=seat.public_player_id, response=parsed, failure_event=None)
    finally:
        structlog.contextvars.reset_contextvars(**tokens)


def _build_failure_outcome(
    *,
    state: GameState,
    seat: Seat,
    phase_id: str,
    reason: str,
    event_type: str,
    payload: dict[str, Any],
    provider_failure: str | None = None,
) -> _SeatOutcome:
    response = coerce_response_failure(state.current_phase, reason)
    record_invalid_action(reason=reason)
    body: dict[str, Any] = {
        "event_type": event_type,
        "phase": phase_id,
        "visibility": "SYSTEM",
        "actor_player_id": seat.public_player_id,
        "payload": payload,
    }
    return _SeatOutcome(
        seat_id=seat.public_player_id,
        response=response,
        failure_event=body,
        provider_failure=provider_failure,
    )


def _expected_action_type(state: GameState, seat: Seat) -> str:
    legal = legal_actions_for(state, seat)
    if not legal.allowed_action_types:
        return ActionType.NOOP.value
    return legal.allowed_action_types[0].value


def _illegal_action_reason(
    state: GameState,
    seat: Seat,
    action: Action,
    phase_id: str,
) -> str | None:
    legal = legal_actions_for(state, seat)
    action_type = action.type
    if action == coerce_to_safe_action(state.current_phase, _REASON_ILLEGAL_ACTION):
        return None
    if action_type not in legal.allowed_action_types:
        return f"{action_type.value} is illegal in {phase_id}"
    if action_requires_target(action_type):
        if action.target is None or action.target not in legal.legal_targets:
            return f"{action_type.value} target is illegal in {phase_id}"
    elif action.target is not None:
        return f"{action_type.value} must not include a target in {phase_id}"
    return None


__all__ = ["TickResponses", "error_kind_vocabulary", "run_tick"]
