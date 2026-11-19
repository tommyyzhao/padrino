"""GameRunner orchestration loop.

`run_game(config, adapter, ranked)` drives one mini-7 game from
``GameCreated`` to ``GameTerminated``. Per phase the loop:

1. emits a ``PhaseStarted`` event,
2. computes the eligible seats from :func:`legal_actions_for`,
3. ticks every eligible seat through the adapter (see :func:`run_tick`),
4. records the per-seat submission events (chat + structured action),
5. dispatches the appropriate phase resolver (day vote or night),
6. emits resolution events (``DayVoteResolved``, ``NightResolved``,
   ``DetectiveResultDelivered``, ``PlayerEliminated``) and a
   ``PhaseResolved`` marker,
7. checks the win condition; if a winner / draw is decided, appends
   ``GameTerminated`` and stops.

If the phase FSM reaches ``TERMINAL`` without a winner the game ends with a
``DRAW`` (``MAX_DAYS_REACHED``).

Every event flows through :func:`apply_event`, so the in-memory
:class:`GameState` stays consistent with the hash-chained event log.

Impure runner module; pure-core code does not import it.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any, Final, Literal, cast

import structlog
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from padrino.analytics.human_stats import refresh_human_player_stats_for_game
from padrino.core.agents.contract import AgentResponse, ResponseError
from padrino.core.engine.event_log import EventLog, StoredEvent
from padrino.core.engine.events import EventAdapter
from padrino.core.engine.legal_actions import legal_actions_for
from padrino.core.engine.phases import next_phase, next_phase_for_state
from padrino.core.engine.reducer import apply_event, initial_state
from padrino.core.engine.resolvers.day_vote import resolve_day_vote
from padrino.core.engine.resolvers.night import resolve_night
from padrino.core.engine.resolvers.trial import resolve_nominations, resolve_trial_vote
from padrino.core.engine.role_assignment import assign_roles
from padrino.core.engine.state import GameState, Phase, Seat
from padrino.core.engine.win_conditions import REASON_MAX_DAYS_REACHED, check_win
from padrino.core.enums import (
    ActionType,
    Faction,
    FundingSource,
    LeagueKind,
    PhaseKind,
    RatingContextKind,
    Role,
)
from padrino.core.observation_privacy import FORBIDDEN_MEMORY_TOKENS
from padrino.core.observations import Observation, format_phase_id
from padrino.core.rulesets import Ruleset as CoreRuleset
from padrino.core.rulesets import get_ruleset, mini7_v1
from padrino.core.rulesets.snapshot import GameRulesSnapshot, assert_ruleset_id_matches_snapshot
from padrino.core.seat_names import validate_seat_names
from padrino.db.game_status import GAME_STATUS_COMPLETED
from padrino.db.repositories import events as events_repo
from padrino.db.repositories import games as games_repo
from padrino.db.repositories import leagues as leagues_repo
from padrino.db.repositories import llm_calls as llm_calls_repo
from padrino.db.repositories import ranked_bans as ranked_bans_repo
from padrino.db.repositories import rating_contexts as rating_contexts_repo
from padrino.economics.call_settlement import (
    CallFundingSettlement,
    reconcile_game_call_settlements,
    settle_persisted_llm_call,
    settle_terminal_reservation,
)
from padrino.economics.completion_reserve import CompletionReserveUnfundedPolicy
from padrino.economics.human_cost_governance import (
    PRICE_BASIS_DEFAULT_ESTIMATE,
    PRICE_BASIS_FALLBACK_TABLE,
    PRICE_BASIS_PROVIDER_RESPONSE_COST,
    fallback_price_table_version,
    has_listed_price,
    price_turn_usd,
)
from padrino.llm.adapter import (
    AdapterResult,
    LlmAdapter,
    ProviderNoContestError,
    adapter_budget_s,
)
from padrino.llm.retry import LlmCallFailed
from padrino.observability.events import (
    EVENT_GAME_COMPLETED,
    EVENT_GAME_STARTED,
    EVENT_PHASE_RESOLVED,
    EVENT_PHASE_STARTED,
    EVENT_PRIVACY_AUDIT_COMPLETED,
    EVENT_PRIVACY_AUDIT_LEAK_DETECTED,
    EVENT_RATING_UPDATED,
)
from padrino.observability.metrics import (
    record_game_completed,
    record_human_rating_firewall_violation,
)
from padrino.observability.privacy_audit import audit_ranked_observations
from padrino.observability.timing import time_phase
from padrino.ratings.human_openskill_service import (
    FirewallViolation,
    HumanGameResult,
    ranked_human_rating_enabled,
    update_human_ratings_for_game,
)
from padrino.ratings.openskill_service import (
    PLACEMENT_DRAW,
    GameResult,
    PlacementGameResult,
    update_placement_ratings_for_game,
    update_ratings_for_completed_pair,
    update_ratings_for_game,
)
from padrino.ratings.solo_rate_service import (
    SoloRateAttempt,
    SoloRateGameResult,
    update_solo_rate_ratings_for_game,
)
from padrino.runner.tick import TickResponses, run_tick
from padrino.seat_naming import random_seat_names
from padrino.settings import Settings, get_settings

_logger = structlog.get_logger("padrino.runner")

MAFIA_CHANNEL_ID: Final[str] = "mafia"
CAUSE_DAY_VOTE: Final[str] = "day_vote"
CAUSE_NIGHT_KILL: Final[str] = "night_kill"
OBSERVATION_FEEDBACK_CODES: Final[frozenset[str]] = frozenset(
    {"ACTION_BLOCKED", "COMMUTER_UNTARGETABLE", "TRACK_RESULT", "WATCH_RESULT"}
)

_RULESETS: dict[str, Any] = {}


class RulesSnapshotMismatchError(ValueError):
    """A supplied rules snapshot does not address the requested ruleset id."""


def _ruleset_for(ruleset_id: str) -> CoreRuleset:
    override = _RULESETS.get(ruleset_id)
    if override is not None:
        return cast(CoreRuleset, override)
    return get_ruleset(ruleset_id)


def _ruleset_for_config(config: GameConfig) -> CoreRuleset:
    snapshot = config.rules_snapshot
    if snapshot is None:
        if config.rules_snapshot_hash is not None:
            raise RulesSnapshotMismatchError("rules_snapshot_pair_required")
        return _ruleset_for(config.ruleset_id)
    try:
        assert_ruleset_id_matches_snapshot(
            ruleset_id=config.ruleset_id,
            snapshot=snapshot,
            rules_snapshot_hash=config.rules_snapshot_hash,
        )
    except ValueError as exc:
        raise RulesSnapshotMismatchError(str(exc)) from exc
    return cast(CoreRuleset, snapshot)


@dataclass(frozen=True, slots=True)
class GameResume:
    """Durable state for resuming a previously-started game loop.

    The event log remains authoritative for deterministic core state. ``phase`` /
    ``deadline_at`` / ``buffer_snapshot`` are the impure runtime scaffolding read
    from ``human_game_runtime`` so the human lane can resume a live phase without
    re-emitting setup or losing buffered input.
    """

    state: GameState
    event_log: EventLog
    phase: str
    deadline_at: Any = None
    buffer_snapshot: Mapping[str, object] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class LlmCallAttribution:
    """Safe durable attribution for one runtime seat's provider calls."""

    funding_source: FundingSource = FundingSource.PLATFORM
    credential_id: uuid.UUID | None = None


@dataclass(frozen=True, slots=True)
class GamePersistence:
    """Optional persistence target for :func:`run_game`.

    When passed, every event flowing through ``_emit`` is mirrored to the
    ``game_events`` table and every adapter call is mirrored to the
    ``llm_calls`` table. ``agent_builds`` maps ``public_player_id`` → build
    UUID for llm_call attribution; unmapped seats persist with
    ``agent_build_id = NULL``.

    On the ``RolesAssigned`` event the runner additionally writes one
    ``game_seats`` row per seat sourced from the event payload; this requires
    ``agent_builds`` to cover every seat in the assignment.

    On the ``GameTerminated`` event the runner sets ``Game.status='COMPLETED'``
    and ``Game.terminal_result={winner, reason, day_terminated}`` in the same
    transaction as the event row and (when applicable) the rating updates so
    partial failures roll back together.

    ``ranked`` carries a persisted league binding for executors that call
    :func:`drive_game_loop` indirectly, such as the human-lane worker.

    ``worker_id`` and ``lease_clock`` are the benchmark scheduler's lease fence:
    when ``worker_id`` is present, terminal persistence re-reads the ``games``
    row inside the finalize transaction and proceeds only while that same
    worker still holds an unexpired per-game lease.
    """

    session_factory: async_sessionmaker[AsyncSession]
    game_id: uuid.UUID
    agent_builds: Mapping[str, uuid.UUID] = field(default_factory=dict)
    llm_call_attributions: Mapping[str, LlmCallAttribution] = field(default_factory=dict)
    # Per-seat sampling params actually sent (public_player_id -> params), recorded
    # on the ``game_seats`` row when the roles are persisted. Omitted seats store None.
    params_sent: Mapping[str, dict[str, Any]] = field(default_factory=dict)
    league_id: uuid.UUID | None = None
    ranked: bool = False
    resume: GameResume | None = None
    settings: Settings | None = None
    worker_id: str | None = None
    lease_clock: Callable[[], Any] | None = None
    settlement_clock: Callable[[], Any] | None = None
    db_write_lock: asyncio.Lock | None = field(default=None, repr=False, compare=False)


class GameConfig(BaseModel):
    """Input config for a single game run."""

    model_config = ConfigDict(frozen=True)

    game_id: str
    game_seed: str
    ruleset_id: str = mini7_v1.RULESET_ID
    rules_snapshot: GameRulesSnapshot | None = None
    rules_snapshot_hash: str | None = None
    timeout_s: float = float(mini7_v1.LLM_TIMEOUT_SECONDS)
    # In-game display names ({public_player_id: name}), injected by the caller
    # (casual games only); validated at game start and recorded in the RolesAssigned
    # payload. None: a ruleset with AUTO_SEAT_NAMES gets seeded first names, any other
    # keeps prompts and the event log byte-identical to a nameless game.
    seat_names: dict[str, str] | None = None
    # False opts a game out of AUTO_SEAT_NAMES. The human lane sets it: its action intake
    # and play surface address seats by engine id and do not resolve names yet.
    auto_seat_names: bool = True


TickRunner = Callable[
    [GameState, EventLog, Sequence[Seat], LlmAdapter, CoreRuleset, bool, float],
    Awaitable[dict[str, AgentResponse]],
]

PhaseSnapshotHook = Callable[[GameState, EventLog, str], Awaitable[None]]


@dataclass(frozen=True, slots=True)
class GameOutcome:
    """Outputs returned to the caller after the game terminates."""

    final_state: GameState
    event_log: EventLog
    llm_calls: tuple[AdapterResult, ...]

    @property
    def seat_assignments(self) -> tuple[Seat, ...]:
        """Convenience alias for ``final_state.seats`` — the post-replay seat roster.

        Useful for callers that want to pass the seat assignments into the
        US-078 privacy auditor (``audit_ranked_observations``) without
        reaching through ``final_state``.
        """
        return self.final_state.seats


class _RecordingAdapter:
    """Wraps an :class:`LlmAdapter` so every :class:`AdapterResult` is captured.

    When ``persistence`` is supplied, each call is also mirrored to the
    ``llm_calls`` table inside its own transaction. Failures still produce a
    persisted row so audit logs remain complete.
    """

    __slots__ = ("_inner", "_persistence", "_sink")

    def __init__(
        self,
        inner: LlmAdapter,
        sink: list[AdapterResult],
        persistence: GamePersistence | None,
    ) -> None:
        self._inner = inner
        self._sink = sink
        self._persistence = persistence

    async def complete(self, observation: Observation) -> AdapterResult:
        started = asyncio.get_running_loop().time()
        try:
            result = await self._inner.complete(observation)
        except ProviderNoContestError as exc:
            persisted_result = exc.result
            if persisted_result is not None:
                persisted_result, _ = await self._record_uncancellable(
                    observation, persisted_result
                )
            raise ProviderNoContestError(
                reason=exc.reason, result=persisted_result, seat=exc.seat
            ) from exc
        except asyncio.CancelledError:
            # The tick's hard deadline cancelled the call: still leave an audit row.
            elapsed_ms = int((asyncio.get_running_loop().time() - started) * 1000)
            with contextlib.suppress(Exception):
                await self._record_uncancellable(observation, _cancelled_result(elapsed_ms))
            raise
        result, no_contest = await self._record_uncancellable(observation, result)
        if no_contest:
            raise ProviderNoContestError(reason="provider_unfunded", result=result)
        return result

    async def _record_uncancellable(
        self, observation: Observation, result: AdapterResult
    ) -> tuple[AdapterResult, bool]:
        """Run :meth:`_record` to completion even if a deadline cancel lands meanwhile.

        A reply that came back was already billed. Cancelling mid-persist would drop it and
        leave half its attempt rows behind, so the cancel is absorbed here and the finished
        result is returned; the outer deadline already had its chance while the model call
        ran. (A genuine task cancel still propagates through the caller's own await.)
        """
        task = asyncio.ensure_future(self._record(observation, result))
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            return await task

    async def _record(
        self, observation: Observation, result: AdapterResult
    ) -> tuple[AdapterResult, bool]:
        """Persist and capture one row per provider attempt, then the final result."""
        no_contest = False
        for attempt in result.attempts:
            row = attempt
            if self._persistence is not None:
                row, attempt_no_contest = await _persist_llm_call(
                    self._persistence, observation, attempt
                )
                no_contest = no_contest or attempt_no_contest
            self._sink.append(row)
        if self._persistence is not None:
            result, final_no_contest = await _persist_llm_call(
                self._persistence, observation, result
            )
            no_contest = no_contest or final_no_contest
        self._sink.append(result)
        return result, no_contest


def _cancelled_result(latency_ms: int) -> AdapterResult:
    """Audit row for a call the runner's deadline cancelled before it returned."""
    reason = "Cancelled: phase deadline exceeded"
    return AdapterResult(
        raw_response="",
        parsed_response=ResponseError(reason="SCHEMA_VIOLATION", details=reason),
        latency_ms=latency_ms,
        status="provider_error",
        error=reason,
        failure=LlmCallFailed(error_kind="CancelledError", error_message=reason, attempts=1),
        failure_reason="TIMEOUT",
    )


def _emit(
    body: dict[str, Any],
    state: GameState,
    event_log: EventLog,
) -> GameState:
    """Append ``body`` to the chain and fold it through the reducer.

    Returns the next :class:`GameState`. Sequence is auto-assigned from the
    current log length so callers do not need to track it.
    """
    sealed = dict(body)
    sealed["sequence"] = len(event_log.events)
    event_log.append(sealed)
    event = EventAdapter.validate_python(sealed)
    return apply_event(state, event)


async def _append_event_row(
    session: AsyncSession,
    persistence: GamePersistence,
    stored: StoredEvent,
) -> None:
    body = stored.body
    await events_repo.append_event(
        session,
        game_id=persistence.game_id,
        sequence=stored.sequence,
        event_type=body["event_type"],
        phase=body["phase"],
        visibility=body["visibility"],
        actor_player_id=body.get("actor_player_id"),
        payload=dict(body.get("payload", {})),
        prev_event_hash=stored.prev_event_hash,
        event_hash=stored.event_hash,
    )
    if body["event_type"] == "PlayerEliminated":
        await games_repo.mark_seat_eliminated(
            session,
            game_id=persistence.game_id,
            public_player_id=body["payload"]["public_player_id"],
            phase=body["phase"],
        )


@asynccontextmanager
async def _persistence_transaction(
    persistence: GamePersistence,
) -> AsyncIterator[AsyncSession]:
    lock = persistence.db_write_lock
    if lock is None:
        async with persistence.session_factory() as session, session.begin():
            yield session
        return
    async with lock, persistence.session_factory() as session, session.begin():
        yield session


async def _persist_stored_event(
    persistence: GamePersistence,
    stored: StoredEvent,
) -> None:
    async with _persistence_transaction(persistence) as session:
        await _append_event_row(session, persistence, stored)


async def _persist_pending_event_rows(
    persistence: GamePersistence,
    event_log: EventLog,
    log_before: int,
) -> None:
    """Mirror every not-yet-persisted ``event_log`` row from ``log_before`` to the DB.

    ``run_tick`` appends failure events (``ActionTimedOut`` / ``OutputInvalid``)
    straight to the in-memory ``event_log`` without folding them through
    ``emit_and_persist``; this is the only place they are mirrored to
    ``game_events``. A paired DB mutation (human seat takeover / chat release)
    may co-commit its OWN event row in the same transaction as the seat/sidecar
    write so the chain never lags that state across a crash — and that
    co-committed event can carry a HIGHER sequence than the failure events
    appended earlier in the same tick. We therefore skip the EXACT set of
    sequences already committed (not a max-sequence threshold, which would drop
    the lower un-persisted failure rows that live below a co-committed row),
    persisting every remaining event and never re-inserting a committed row
    (which would trip ``uq_game_event_sequence``).
    """
    pending = event_log.events[log_before:]
    if not pending:
        return
    async with persistence.session_factory() as session:
        already_persisted = await events_repo.persisted_sequences_from(
            session, persistence.game_id, from_sequence=log_before
        )
    for stored in pending:
        if stored.sequence in already_persisted:
            continue
        await _persist_stored_event(persistence, stored)


async def _persist_roles_assigned(
    persistence: GamePersistence,
    stored: StoredEvent,
) -> None:
    """Persist the ``RolesAssigned`` event row and one ``game_seats`` row per seat.

    Both writes share one ``session.begin()`` so the event row and the seat
    rows are committed atomically. Skips the seat backfill when
    ``persistence.agent_builds`` does not cover every seat in the payload —
    callers that drive ``run_game`` without per-seat builds (legacy tests
    using ``persistence=None``-style flows) still get the event row.
    """
    assignments = stored.body.get("payload", {}).get("assignments", [])
    seat_specs: list[dict[str, Any]] = []
    for entry in assignments:
        public_id = entry["public_player_id"]
        ab_id = persistence.agent_builds.get(public_id)
        if ab_id is None:
            seat_specs = []
            break
        seat_specs.append(
            {
                "public_player_id": public_id,
                "seat_index": entry["seat_index"],
                "agent_build_id": ab_id,
                "role": entry["role"],
                "faction": entry["faction"],
            }
        )

    async with _persistence_transaction(persistence) as session:
        await _append_event_row(session, persistence, stored)
        for spec in seat_specs:
            await games_repo.add_seat(
                session,
                game_id=persistence.game_id,
                public_player_id=spec["public_player_id"],
                seat_index=spec["seat_index"],
                agent_build_id=spec["agent_build_id"],
                role=spec["role"],
                faction=spec["faction"],
                alive=True,
                params_sent=persistence.params_sent.get(spec["public_player_id"]),
                reasoning_effort=_reasoning_effort_sent(
                    persistence.params_sent.get(spec["public_player_id"])
                ),
            )


def _reasoning_effort_sent(params: Mapping[str, Any] | None) -> str | None:
    """Reasoning effort the request actually carried, else None (never invented)."""
    if not params:
        return None
    direct = params.get("reasoning_effort")
    if isinstance(direct, str) and direct:
        return direct
    nested = params.get("reasoning")
    effort = nested.get("effort") if isinstance(nested, Mapping) else None
    return effort if isinstance(effort, str) and effort else None


def _should_apply_ratings(
    persistence: GamePersistence,
    ranked: bool,
    state: GameState,
) -> bool:
    if not ranked or persistence.league_id is None or not persistence.agent_builds:
        return False
    if state.terminal_result not in ("TOWN", "MAFIA", "DRAW"):
        return False
    return all(s.public_player_id in persistence.agent_builds for s in state.seats)


def _should_apply_solo_rate(
    persistence: GamePersistence,
    ranked: bool,
    state: GameState,
) -> bool:
    if not ranked or not persistence.agent_builds:
        return False
    if state.terminal_result is None:
        return False
    if not any(s.role is Role.JESTER for s in state.seats):
        return False
    return all(s.public_player_id in persistence.agent_builds for s in state.seats)


async def _should_apply_human_ratings(
    session: AsyncSession,
    persistence: GamePersistence,
    ranked: bool,
    state: GameState,
) -> bool:
    if not ranked or persistence.league_id is None:
        return False
    if state.terminal_result not in ("TOWN", "MAFIA", "DRAW"):
        return False
    league = await leagues_repo.get(session, persistence.league_id)
    if league is None:
        return False
    return league.kind == LeagueKind.HUMANS_INCLUDED.value and league.ranked is True


async def _ranked_banned_principal_ids_for_game(
    session: AsyncSession,
    *,
    game_id: uuid.UUID,
    now: Any,
) -> set[uuid.UUID]:
    seats = await games_repo.list_seats(session, game_id)
    principal_ids = {
        seat.occupant_principal_id for seat in seats if seat.occupant_principal_id is not None
    }
    return await ranked_bans_repo.active_ranked_banned_principal_ids(
        session,
        principal_ids=principal_ids,
        now=now,
    )


def _should_apply_placement(
    persistence: GamePersistence,
    ranked: bool,
    state: GameState,
    game: Any | None,
) -> bool:
    if not ranked or not persistence.agent_builds:
        return False
    if game is None or game.pair_id is not None:
        return False
    if state.terminal_result is None:
        return False
    if not all(s.public_player_id in persistence.agent_builds for s in state.seats):
        return False
    declared = rating_contexts_repo.declared_for_ruleset(game.ruleset_id)
    if declared is None:
        return False
    return declared.kind is RatingContextKind.PLACEMENT and not declared.is_canonical


def _solo_rate_result_for(state: GameState, game_id: uuid.UUID) -> SoloRateGameResult | None:
    jester_attempts = tuple(
        SoloRateAttempt(
            public_player_id=seat.public_player_id,
            role=Role.JESTER.value,
            succeeded=state.terminal_result == "JESTER",
        )
        for seat in state.seats
        if seat.role is Role.JESTER
    )
    if not jester_attempts:
        return None
    return SoloRateGameResult(
        game_id=game_id,
        outcome_label="JESTER_LYNCH_BAIT",
        attempts=jester_attempts,
    )


def _placement_result_for(state: GameState, game_id: uuid.UUID) -> PlacementGameResult | None:
    assert state.terminal_result is not None
    seat_groups = {seat.public_player_id: seat.faction.value for seat in state.seats}
    groups = set(seat_groups.values())
    if state.terminal_result != PLACEMENT_DRAW and state.terminal_result not in groups:
        _logger.warning(
            "placement.rating.skipped",
            game_id=str(game_id),
            winner=state.terminal_result,
            reason="winner_not_in_seat_groups",
            seat_groups=sorted(groups),
        )
        return None
    return PlacementGameResult(
        game_id=game_id,
        winner=state.terminal_result,
        seat_groups=seat_groups,
    )


async def _apply_placement_after_finalization(
    persistence: GamePersistence,
    game_result: PlacementGameResult,
) -> None:
    """Best-effort placement scoring after terminal state is durable."""
    try:
        async with persistence.session_factory() as session, session.begin():
            events = await update_placement_ratings_for_game(
                session,
                game_result=game_result,
                agent_builds_by_seat=persistence.agent_builds,
            )
    except Exception:
        _logger.exception(
            "placement.rating.skipped",
            game_id=str(persistence.game_id),
            winner=game_result.winner,
            reason="placement_rating_failed",
        )
        return
    if events:
        _logger.info(
            "placement.rating.updated",
            game_id=str(persistence.game_id),
            winner=game_result.winner,
            events=len(events),
        )


def _lease_fence_allows_finalize(
    persistence: GamePersistence,
    game: Any | None,
) -> bool:
    worker_id = persistence.worker_id
    if worker_id is None:
        return True
    if game is None:
        _logger.info(
            "game.finalize.lease_fence_blocked",
            game_id=str(persistence.game_id),
            worker_id=worker_id,
            reason="missing_game",
        )
        return False
    lease_clock = persistence.lease_clock
    if lease_clock is None:
        _logger.info(
            "game.finalize.lease_fence_blocked",
            game_id=str(persistence.game_id),
            worker_id=worker_id,
            reason="missing_lease_clock",
        )
        return False
    if game.leased_by != worker_id:
        _logger.info(
            "game.finalize.lease_fence_blocked",
            game_id=str(persistence.game_id),
            worker_id=worker_id,
            leased_by=game.leased_by,
            reason="worker_mismatch",
        )
        return False
    expires_at = game.lease_expires_at
    if expires_at is None:
        _logger.info(
            "game.finalize.lease_fence_blocked",
            game_id=str(persistence.game_id),
            worker_id=worker_id,
            reason="missing_lease_expiry",
        )
        return False
    if games_repo._aware(expires_at) <= games_repo._aware(lease_clock()):
        _logger.info(
            "game.finalize.lease_fence_blocked",
            game_id=str(persistence.game_id),
            worker_id=worker_id,
            reason="lease_expired",
        )
        return False
    return True


async def _persist_terminated_event(
    persistence: GamePersistence,
    stored: StoredEvent,
    state: GameState,
    ranked: bool,
    day_terminated: int,
) -> None:
    """Persist the ``GameTerminated`` row, game-row finalize, and ratings."""
    apply_ratings = _should_apply_ratings(persistence, ranked, state)
    apply_solo_rate = _should_apply_solo_rate(persistence, ranked, state)
    apply_human_ratings = False
    placement_result: PlacementGameResult | None = None
    terminal_result_payload: dict[str, Any] = {
        "winner": state.terminal_result,
        "reason": state.terminal_reason,
        "day_terminated": day_terminated,
    }
    async with _persistence_transaction(persistence) as session:
        game = await games_repo.get(session, persistence.game_id)
        if game is not None and game.status == GAME_STATUS_COMPLETED:
            _logger.info(
                "Game already terminated and completed; skipping rating application and status updates.",
                game_id=str(persistence.game_id),
            )
            return
        if not _lease_fence_allows_finalize(persistence, game):
            return
        if persistence.settlement_clock is not None:
            settlement_settings = persistence.settings or get_settings()
            settlement_now = persistence.settlement_clock()
            await reconcile_game_call_settlements(
                session,
                game_id=persistence.game_id,
                global_cap_micros=settlement_settings.padrino_openrouter_completion_reserve_global_micros,
                now=settlement_now,
            )
            await settle_terminal_reservation(
                session,
                game_id=persistence.game_id,
                now=settlement_now,
            )
        apply_human_ratings = await _should_apply_human_ratings(session, persistence, ranked, state)
        apply_placement = _should_apply_placement(persistence, ranked, state, game)
        if apply_placement:
            placement_result = _placement_result_for(state, persistence.game_id)

        await _append_event_row(session, persistence, stored)
        completed_game = await games_repo.update_status(
            session,
            persistence.game_id,
            status=GAME_STATUS_COMPLETED,
            terminal_result=terminal_result_payload,
            current_phase=stored.body["phase"],
            event_hash_head=stored.event_hash,
            stamp_completed_at=True,
        )
        completed_at = None if completed_game is None else completed_game.completed_at
        if apply_ratings:
            assert persistence.league_id is not None
            if game is not None and game.pair_id is not None:
                rating_events = await update_ratings_for_completed_pair(
                    session,
                    league_id=persistence.league_id,
                    pair_id=game.pair_id,
                )
                rated_seat_count = len(persistence.agent_builds)
                winner = cast(Literal["TOWN", "MAFIA", "DRAW"], state.terminal_result)
            else:
                winner = cast(Literal["TOWN", "MAFIA", "DRAW"], state.terminal_result)
                seat_factions: dict[str, Faction] = {
                    s.public_player_id: s.faction for s in state.seats
                }
                agent_builds_by_seat: dict[str, uuid.UUID] = {
                    sid: persistence.agent_builds[sid] for sid in seat_factions
                }
                rating_events = await update_ratings_for_game(
                    session,
                    league_id=persistence.league_id,
                    game_result=GameResult(
                        game_id=persistence.game_id,
                        winner=winner,
                        seat_factions=seat_factions,
                    ),
                    agent_builds_by_seat=agent_builds_by_seat,
                )
                rated_seat_count = len(agent_builds_by_seat)
            if rating_events:
                _logger.info(
                    EVENT_RATING_UPDATED,
                    league_id=str(persistence.league_id),
                    winner=winner,
                    seats=rated_seat_count,
                )
        if apply_human_ratings:
            assert persistence.league_id is not None
            settings = persistence.settings or get_settings()
            human_winner = cast(Literal["TOWN", "MAFIA", "DRAW"], state.terminal_result)
            if completed_at is None:
                msg = "completed game missing completed_at after terminal update"
                raise RuntimeError(msg)
            rating_now = completed_at
            ranked_banned_principal_ids = await _ranked_banned_principal_ids_for_game(
                session,
                game_id=persistence.game_id,
                now=rating_now,
            )
            try:
                human_events = await update_human_ratings_for_game(
                    session,
                    league_id=persistence.league_id,
                    ranked=ranked,
                    game_result=HumanGameResult(
                        game_id=persistence.game_id,
                        winner=human_winner,
                    ),
                    rating_enabled=ranked_human_rating_enabled(settings),
                    ranked_banned_principal_ids=ranked_banned_principal_ids,
                    now=rating_now,
                )
            except FirewallViolation as exc:
                record_human_rating_firewall_violation(league_kind=exc.league_kind)
                _logger.error(
                    "human.rating.finalize_skipped_firewall_violation",
                    game_id=str(persistence.game_id),
                    league_id=str(exc.league_id),
                    kind=exc.league_kind,
                    winner=human_winner,
                    error=str(exc),
                )
                human_events = []
            if human_events:
                _logger.info(
                    "human.rating.updated",
                    league_id=str(persistence.league_id),
                    winner=human_winner,
                    seats=len(human_events),
                )
        if apply_solo_rate:
            solo_result = _solo_rate_result_for(state, persistence.game_id)
            if solo_result is not None:
                await update_solo_rate_ratings_for_game(
                    session,
                    game_result=solo_result,
                    agent_builds_by_seat=persistence.agent_builds,
                )
        await refresh_human_player_stats_for_game(
            session,
            persistence.game_id,
            now=completed_at,
        )
    if placement_result is not None:
        await _apply_placement_after_finalization(persistence, placement_result)


def _request_prompt_hash(observation: Observation) -> str:
    raw = observation.model_dump_json().encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _parsed_response_to_json(result: AdapterResult) -> dict[str, Any] | None:
    parsed = result.parsed_response
    if isinstance(parsed, AgentResponse):
        return parsed.model_dump(mode="json")
    if isinstance(parsed, ResponseError):
        return parsed.model_dump(mode="json")
    return None


_UNBILLED_RESULT_STATUSES: Final[frozenset[str]] = frozenset(
    {"provider_error", "primary_failed", "both_failed", "exhausted"}
)


@dataclass(frozen=True)
class _PricingStamp:
    cost_usd: float | None
    price_basis: str | None
    price_table_version: str | None


def _pricing_stamp(persistence: GamePersistence, result: AdapterResult) -> _PricingStamp:
    if result.cost_usd is None:
        if result.status in _UNBILLED_RESULT_STATUSES:
            return _PricingStamp(None, None, None)
        if (
            result.raw_response == ""
            and result.input_tokens is None
            and result.output_tokens is None
        ):
            return _PricingStamp(None, None, None)
    settings = persistence.settings or get_settings()
    if result.cost_usd is not None:
        return _PricingStamp(result.cost_usd, PRICE_BASIS_PROVIDER_RESPONSE_COST, None)
    if result.input_tokens is None and result.output_tokens is None:
        return _PricingStamp(None, None, None)
    model = result.model_id or "default"
    cost_usd = price_turn_usd(
        settings,
        response_cost=None,
        model=model,
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
    )
    # Unlisted model: the catch-all estimate keeps spend caps fail-closed, but is stamped
    # distinctly so reports never present it as a real cost.
    basis = (
        PRICE_BASIS_FALLBACK_TABLE
        if has_listed_price(settings, model)
        else PRICE_BASIS_DEFAULT_ESTIMATE
    )
    return _PricingStamp(cost_usd, basis, fallback_price_table_version(settings))


def _priced_cost_usd(persistence: GamePersistence, result: AdapterResult) -> float | None:
    return _pricing_stamp(persistence, result).cost_usd


async def _persist_llm_call(
    persistence: GamePersistence,
    observation: Observation,
    result: AdapterResult,
) -> tuple[AdapterResult, bool]:
    request_json = observation.model_dump(mode="json")
    failure = result.failure
    pricing = _pricing_stamp(persistence, result)
    openrouter_audit = result.openrouter_audit
    attribution = persistence.llm_call_attributions.get(observation.you.player_id)
    funding_source = (
        attribution.funding_source.value
        if attribution is not None
        else FundingSource.PLATFORM.value
    )
    routing_metadata = (
        dict(openrouter_audit.routing_metadata) if openrouter_audit is not None else {}
    )
    async with _persistence_transaction(persistence) as session:
        call = await llm_calls_repo.record_call(
            session,
            game_id=persistence.game_id,
            agent_build_id=persistence.agent_builds.get(observation.you.player_id),
            public_player_id=observation.you.player_id,
            phase=observation.phase,
            request_json=request_json,
            request_prompt_hash=_request_prompt_hash(observation),
            status=result.status,
            raw_response=result.raw_response,
            parsed_response=_parsed_response_to_json(result),
            error=result.error,
            error_kind=failure.error_kind if failure is not None else None,
            error_message=failure.error_message if failure is not None else None,
            latency_ms=result.latency_ms,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            cost_usd=pricing.cost_usd,
            price_basis=pricing.price_basis,
            price_table_version=pricing.price_table_version,
            funding_source=funding_source,
            provider_credential_id=(attribution.credential_id if attribution is not None else None),
            provider_response_id=result.provider_response_id,
            served_model=result.served_model,
            reasoning_tokens=result.reasoning_tokens,
            cached_tokens=result.cached_tokens,
            finish_reason=result.finish_reason,
            attempt_index=result.attempt_index,
            request_sha256=result.request_sha256,
            openrouter_requested_model_slug=(
                openrouter_audit.requested_model_slug
                if openrouter_audit is not None
                else result.model_id
            ),
            openrouter_actual_model=(
                openrouter_audit.actual_model if openrouter_audit is not None else None
            ),
            openrouter_actual_provider=(
                openrouter_audit.actual_provider if openrouter_audit is not None else None
            ),
            openrouter_actual_endpoint=(
                openrouter_audit.actual_endpoint if openrouter_audit is not None else None
            ),
            openrouter_generation_id=(
                openrouter_audit.generation_id if openrouter_audit is not None else None
            ),
            openrouter_routing_metadata=routing_metadata or None,
            openrouter_catalog_snapshot_id=(
                openrouter_audit.catalog_snapshot_id if openrouter_audit is not None else None
            ),
            openrouter_routing_policy_hash=(
                openrouter_audit.routing_policy_hash if openrouter_audit is not None else None
            ),
        )
        if result.served_model is not None:
            # First served model wins on the seat; each call row keeps its own.
            await games_repo.set_seat_served_model(
                session,
                game_id=persistence.game_id,
                public_player_id=observation.you.player_id,
                served_model=result.served_model,
            )
        settlement: CallFundingSettlement | None = None
        if pricing.cost_usd is not None and persistence.settlement_clock is not None:
            settings = persistence.settings or get_settings()
            settlement = await settle_persisted_llm_call(
                session,
                call=call,
                global_cap_micros=settings.padrino_openrouter_completion_reserve_global_micros,
                now=persistence.settlement_clock(),
            )
        if settlement is None or settlement.unfunded_micros == 0:
            return result, False
        exhausted = result.model_copy(
            update={
                "status": "exhausted",
                "error": "provider_unfunded",
                "failure": None,
            }
        )
        call.status = exhausted.status
        call.error = exhausted.error
        no_contest = settlement.policy is CompletionReserveUnfundedPolicy.NO_CONTEST
        return exhausted, no_contest


def _eligible_seats(state: GameState) -> list[Seat]:
    return [
        seat for seat in state.living_seats() if legal_actions_for(state, seat).allowed_action_types
    ]


def _phase_started_without_resolution(event_log: EventLog, phase_id: str) -> bool:
    """Return whether ``phase_id`` has a committed start but no resolution yet.

    Rehydrated human games may restart after ``PhaseStarted`` has already been
    persisted. In that case the loop must resume the tick for that phase, not
    append a second ``PhaseStarted`` row at the existing hash-chain head.
    """
    for stored in reversed(event_log.events):
        body = stored.body
        if body.get("phase") != phase_id:
            continue
        event_type = body.get("event_type")
        if event_type == "PhaseResolved":
            return False
        if event_type == "PhaseStarted":
            return True
    return False


def _resume_phase(state: GameState, event_log: EventLog, ruleset: Any) -> tuple[Phase, bool]:
    """Return ``(phase, already_started)`` for a rehydrated game state."""
    if state.current_phase.kind is PhaseKind.TERMINAL:
        return state.current_phase, True
    phase_id = format_phase_id(state.current_phase)
    if _phase_started_without_resolution(event_log, phase_id):
        return state.current_phase, True
    return next_phase_for_state(state, ruleset), False


def _benchmark_tick_runner() -> TickRunner:
    """Per-game benchmark tick barrier that carries each seat's ``memory_update`` forward.

    The latest non-empty update replaces the seat's memory and is shown to that seat only,
    capped at the ruleset limit. A coerced failure carries an empty update, so a timeout or
    bad reply never wipes it. In ranked games an update naming a forbidden identity token is
    dropped rather than aborting the tick. ponytail: memory lives in this closure, so a
    resumed game restarts with empty memories; persist it if mid-game resume is used for
    pilots.
    """
    memories: dict[str, str] = {}

    async def run(
        state: GameState,
        event_log: EventLog,
        eligible_seats: Sequence[Seat],
        adapter: LlmAdapter,
        ruleset: CoreRuleset,
        ranked: bool,
        timeout_s: float,
    ) -> dict[str, AgentResponse]:
        responses = await run_tick(
            state,
            event_log,
            eligible_seats,
            adapter,
            timeout_s=timeout_s,
            ruleset=ruleset,
            ranked=ranked,
            private_memories=memories,
        )
        for seat_id, response in responses.items():
            update = response.memory_update[: ruleset.MEMORY_UPDATE_MAX_CHARS]
            if not update.strip():
                continue
            if ranked and any(t in update.lower() for t in FORBIDDEN_MEMORY_TOKENS):
                continue
            memories[seat_id] = update
        return responses

    return run


_PUBLIC_MESSAGE_PHASE_KINDS: Final[frozenset[PhaseKind]] = frozenset(
    {
        PhaseKind.DAY_DISCUSSION,
        PhaseKind.DAY_VOTE,
        PhaseKind.DAY_NOMINATION,
        PhaseKind.DAY_DEFENSE,
        PhaseKind.DAY_TRIAL_VOTE,
    }
)


def _submission_events_for(
    seat: Seat,
    response: AgentResponse,
    phase_kind: PhaseKind,
    phase_id: str,
    discussion_round: int,
) -> list[dict[str, Any]]:
    """Translate one seat's :class:`AgentResponse` into the events it implies.

    Phase-gated:

    * Public messages only emit in the day phases (discussion, vote, nomination,
      defense, trial vote).
    * Private messages only emit for mafia seats in the mafia-channel phases.
    * Structured actions only emit when the action type matches the phase.
    """
    events: list[dict[str, Any]] = []
    seat_id = seat.public_player_id

    if response.public_message and phase_kind in _PUBLIC_MESSAGE_PHASE_KINDS:
        round_index = discussion_round if phase_kind is PhaseKind.DAY_DISCUSSION else None
        events.append(
            {
                "event_type": "PublicMessageSubmitted",
                "phase": phase_id,
                "visibility": "PUBLIC",
                "actor_player_id": seat_id,
                "payload": {"text": response.public_message, "round_index": round_index},
            }
        )

    if (
        response.private_message
        and seat.faction is Faction.MAFIA
        and phase_kind in (PhaseKind.NIGHT_0_MAFIA_INTRO, PhaseKind.NIGHT_MAFIA_DISCUSSION)
    ):
        events.append(
            {
                "event_type": "PrivateMessageSubmitted",
                "phase": phase_id,
                "visibility": "PRIVATE",
                "actor_player_id": seat_id,
                "payload": {
                    "text": response.private_message,
                    "channel_id": MAFIA_CHANNEL_ID,
                },
            }
        )

    action = response.action
    if phase_kind is PhaseKind.DAY_VOTE:
        if action.type is ActionType.VOTE:
            events.append(
                {
                    "event_type": "VoteSubmitted",
                    "phase": phase_id,
                    "visibility": "PUBLIC",
                    "actor_player_id": seat_id,
                    "payload": {"target": action.target, "is_abstain": False},
                }
            )
        elif action.type is ActionType.ABSTAIN:
            events.append(
                {
                    "event_type": "VoteSubmitted",
                    "phase": phase_id,
                    "visibility": "PUBLIC",
                    "actor_player_id": seat_id,
                    "payload": {"target": None, "is_abstain": True},
                }
            )
    elif phase_kind is PhaseKind.DAY_NOMINATION:
        if action.type is ActionType.NOMINATE:
            events.append(
                {
                    "event_type": "NominationSubmitted",
                    "phase": phase_id,
                    "visibility": "PUBLIC",
                    "actor_player_id": seat_id,
                    "payload": {"target": action.target},
                }
            )
    elif phase_kind is PhaseKind.DAY_TRIAL_VOTE:
        if action.type in (ActionType.GUILTY, ActionType.INNOCENT, ActionType.ABSTAIN):
            events.append(
                {
                    "event_type": "TrialVoteSubmitted",
                    "phase": phase_id,
                    "visibility": "PUBLIC",
                    "actor_player_id": seat_id,
                    "payload": {"verdict": action.type.value},
                }
            )
    elif phase_kind is PhaseKind.NIGHT_ACTIONS:
        if action.type is ActionType.MAFIA_KILL:
            events.append(
                {
                    "event_type": "MafiaKillVoteSubmitted",
                    "phase": phase_id,
                    "visibility": "PRIVATE",
                    "actor_player_id": seat_id,
                    "payload": {"target": action.target},
                }
            )
        elif action.type is ActionType.PROTECT:
            events.append(
                {
                    "event_type": "ProtectSubmitted",
                    "phase": phase_id,
                    "visibility": "PRIVATE",
                    "actor_player_id": seat_id,
                    "payload": {"target": action.target},
                }
            )
        elif action.type is ActionType.INVESTIGATE:
            events.append(
                {
                    "event_type": "InvestigateSubmitted",
                    "phase": phase_id,
                    "visibility": "PRIVATE",
                    "actor_player_id": seat_id,
                    "payload": {"target": action.target},
                }
            )
        elif action.type is ActionType.ROLEBLOCK:
            events.append(
                {
                    "event_type": "RoleblockSubmitted",
                    "phase": phase_id,
                    "visibility": "PRIVATE",
                    "actor_player_id": seat_id,
                    "payload": {"target": action.target},
                }
            )
        elif action.type is ActionType.FRAME:
            events.append(
                {
                    "event_type": "FrameSubmitted",
                    "phase": phase_id,
                    "visibility": "PRIVATE",
                    "actor_player_id": seat_id,
                    "payload": {"target": action.target},
                }
            )
        elif action.type is ActionType.TRACK:
            events.append(
                {
                    "event_type": "TrackSubmitted",
                    "phase": phase_id,
                    "visibility": "PRIVATE",
                    "actor_player_id": seat_id,
                    "payload": {"target": action.target},
                }
            )
        elif action.type is ActionType.WATCH:
            events.append(
                {
                    "event_type": "WatchSubmitted",
                    "phase": phase_id,
                    "visibility": "PRIVATE",
                    "actor_player_id": seat_id,
                    "payload": {"target": action.target},
                }
            )
        elif action.type is ActionType.CLEAN:
            events.append(
                {
                    "event_type": "CleanSubmitted",
                    "phase": phase_id,
                    "visibility": "PRIVATE",
                    "actor_player_id": seat_id,
                    "payload": {"target": action.target},
                }
            )
        elif action.type is ActionType.SERIAL_KILL:
            events.append(
                {
                    "event_type": "SerialKillSubmitted",
                    "phase": phase_id,
                    "visibility": "PRIVATE",
                    "actor_player_id": seat_id,
                    "payload": {"target": action.target},
                }
            )

    return events


def _eliminated_payload(
    public_player_id: str,
    role: Role | None,
    faction: Faction | None,
    cause: str,
    reveal_role_on_death: bool,
) -> dict[str, Any]:
    payload: dict[str, Any] = {"public_player_id": public_player_id, "cause": cause}
    if role is not None:
        payload["role"] = role.value
    if faction is not None:
        payload["faction"] = faction.value
    if reveal_role_on_death:
        payload["role_revealed"] = True
    return payload


def _resolve_day_vote_events(
    state: GameState,
    responses: Mapping[str, AgentResponse],
    phase_id: str,
    reveal_role_on_death: bool = False,
) -> list[dict[str, Any]]:
    submissions = {sid: r.action for sid, r in responses.items()}
    result = resolve_day_vote(state, submissions)
    payload: dict[str, Any] = {
        "eliminated": result.eliminated,
        "vote_tally": dict(result.vote_tally),
        "reason": result.reason,
    }
    if any(weight != 1 for weight in result.voter_weights.values()):
        payload["voter_weights"] = dict(result.voter_weights)
        payload["total_vote_weight"] = result.total_vote_weight
        payload["hammer_threshold"] = result.hammer_threshold

    events: list[dict[str, Any]] = [
        {
            "event_type": "DayVoteResolved",
            "phase": phase_id,
            "visibility": "PUBLIC",
            "actor_player_id": None,
            "payload": payload,
        }
    ]
    if result.eliminated is not None:
        target_seat = state.seat_by_public_id(result.eliminated)
        if target_seat is not None:
            events.append(
                {
                    "event_type": "PlayerEliminated",
                    "phase": phase_id,
                    "visibility": "PUBLIC",
                    "actor_player_id": None,
                    "payload": _eliminated_payload(
                        result.eliminated,
                        target_seat.role,
                        target_seat.faction,
                        CAUSE_DAY_VOTE,
                        reveal_role_on_death,
                    ),
                }
            )
    return events


def _resolve_nomination_events(
    state: GameState,
    responses: Mapping[str, AgentResponse],
    phase_id: str,
    threshold: int,
) -> list[dict[str, Any]]:
    submissions = {sid: r.action for sid, r in responses.items()}
    result = resolve_nominations(state, submissions, threshold)
    return [
        {
            "event_type": "NominationResolved",
            "phase": phase_id,
            "visibility": "PUBLIC",
            "actor_player_id": None,
            "payload": {
                "accused": result.accused,
                "nomination_tally": dict(result.nomination_tally),
                "reason": result.reason,
            },
        }
    ]


def _resolve_trial_events(
    state: GameState,
    responses: Mapping[str, AgentResponse],
    phase_id: str,
    reveal_role_on_death: bool,
) -> list[dict[str, Any]]:
    accused = state.accused
    if accused is None:
        return []
    submissions = {sid: r.action for sid, r in responses.items()}
    result = resolve_trial_vote(state, accused, submissions)
    events: list[dict[str, Any]] = [
        {
            "event_type": "TrialResolved",
            "phase": phase_id,
            "visibility": "PUBLIC",
            "actor_player_id": None,
            "payload": {
                "accused": result.accused,
                "guilty": result.guilty,
                "innocent": result.innocent,
                "abstain": result.abstain,
                "eligible_voters": result.eligible_voters,
                "guilty_threshold": result.guilty_threshold,
                "eliminated": result.eliminated,
                "reason": result.reason,
            },
        }
    ]
    if result.eliminated is not None:
        seat = state.seat_by_public_id(result.eliminated)
        if seat is not None:
            events.append(
                {
                    "event_type": "PlayerEliminated",
                    "phase": phase_id,
                    "visibility": "PUBLIC",
                    "actor_player_id": None,
                    "payload": _eliminated_payload(
                        result.eliminated,
                        seat.role,
                        seat.faction,
                        CAUSE_DAY_VOTE,
                        reveal_role_on_death,
                    ),
                }
            )
    return events


def _resolve_night_events(
    state: GameState,
    responses: Mapping[str, AgentResponse],
    phase_id: str,
    reveal_role_on_death: bool = False,
) -> list[dict[str, Any]]:
    submissions = {sid: r.action for sid, r in responses.items()}
    night = resolve_night(state, submissions)
    night_payload: dict[str, Any] = {
        "eliminated": night.eliminated,
        "protected": night.protected,
        "mafia_kill_target": night.mafia_kill_target,
    }
    if night.cleaned_deaths:
        night_payload["cleaned_deaths"] = night.cleaned_deaths
        night_payload["clean_spent_actor_ids"] = night.clean_spent_actor_ids
    if night.framed_targets:
        night_payload["framed_targets"] = night.framed_targets
        night_payload["frame_spent_actor_ids"] = night.frame_spent_actor_ids
    if night.serial_kill_target is not None:
        night_payload["serial_kill_target"] = night.serial_kill_target
        night_payload["eliminated_player_ids"] = night.eliminated_player_ids
    elif len(night.eliminated_player_ids) > 1:
        night_payload["eliminated_player_ids"] = night.eliminated_player_ids
    events: list[dict[str, Any]] = [
        {
            "event_type": "NightResolved",
            "phase": phase_id,
            "visibility": "SYSTEM",
            "actor_player_id": None,
            "payload": night_payload,
        }
    ]
    for eliminated in night.eliminated_player_ids:
        death_reveal = next(
            (reveal for reveal in night.death_reveals if reveal.public_player_id == eliminated),
            None,
        )
        if death_reveal is not None:
            events.append(
                {
                    "event_type": "PlayerEliminated",
                    "phase": phase_id,
                    "visibility": "PUBLIC",
                    "actor_player_id": None,
                    "payload": _eliminated_payload(
                        death_reveal.public_player_id,
                        death_reveal.role,
                        death_reveal.faction,
                        CAUSE_NIGHT_KILL,
                        reveal_role_on_death,
                    ),
                }
            )
    if night.detective_finding is not None:
        detective_seat = next((s for s in state.seats if s.role is Role.DETECTIVE), None)
        if detective_seat is not None:
            target, finding = night.detective_finding
            events.append(
                {
                    "event_type": "DetectiveResultDelivered",
                    "phase": phase_id,
                    "visibility": "PRIVATE",
                    "actor_player_id": detective_seat.public_player_id,
                    "payload": {"target": target, "finding": finding},
                }
            )
    for feedback in night.feedback:
        if feedback.code not in OBSERVATION_FEEDBACK_CODES:
            continue
        events.append(
            {
                "event_type": "NightFeedbackDelivered",
                "phase": phase_id,
                "visibility": "PRIVATE",
                "actor_player_id": feedback.recipient,
                "payload": {
                    "code": feedback.code,
                    "target": feedback.target,
                    "finding": feedback.finding,
                    "visited_player_ids": feedback.visited_player_ids,
                    "visitor_player_ids": feedback.visitor_player_ids,
                },
            }
        )
    return events


# Time the runner's outer deadline must keep beyond the adapter's own budget so persisting
# the attempt rows of a reply that just came back never races the cancel.
PERSISTENCE_SLACK_S: Final[float] = 2.0


def effective_phase_timeout_s(config_timeout_s: float, adapter: object) -> float:
    """Outer per-call deadline: never shorter than the adapter's budget plus persistence slack.

    The adapter's budget is the source of truth; ``config.timeout_s`` (ruleset default 45s)
    only ever raises it, so a configured ``padrino_llm_timeout_seconds`` above the ruleset
    value cannot cause the outer ``wait_for`` to cancel a call the adapter still budgets for.
    """
    budget = adapter_budget_s(adapter)
    if budget is None:
        return config_timeout_s
    return max(config_timeout_s, budget + PERSISTENCE_SLACK_S)


async def drive_game_loop(
    config: GameConfig,
    adapter: LlmAdapter,
    ranked: bool,
    *,
    persistence: GamePersistence | None = None,
    tick_runner: TickRunner | None = None,
    resume: GameResume | None = None,
    phase_snapshot: PhaseSnapshotHook | None = None,
) -> GameOutcome:
    """Run a full game start-to-finish with an injectable per-phase tick runner.

    When ``persistence`` is supplied, every event flowing through the runner
    is also persisted to the ``game_events`` table and every LLM call is
    persisted to ``llm_calls``. The in-memory event log and DB rows stay in
    lockstep — failure to persist propagates as an exception.

    ``tick_runner`` defaults to the benchmark tick barrier. The human lane uses
    the same deterministic game loop but supplies a human-aware tick wrapper.
    """
    if ranked and config.seat_names is not None:
        # Hard rule 3: ranked names are always generated and never carry model identity.
        raise ValueError("ranked games take no caller-supplied seat_names")
    ruleset = _ruleset_for_config(config)
    reveal_role_on_death = bool(getattr(ruleset, "REVEAL_ROLE_ON_DEATH", False))
    nomination_threshold = int(getattr(ruleset, "NOMINATION_THRESHOLD", 2))
    phase_timeout_s = effective_phase_timeout_s(config.timeout_s, adapter)
    if phase_timeout_s != config.timeout_s:
        _logger.warning(
            "game.timeout_raised_to_adapter_budget",
            configured_timeout_s=config.timeout_s,
            effective_timeout_s=phase_timeout_s,
        )
    event_log = resume.event_log if resume is not None else EventLog()
    llm_calls: list[AdapterResult] = []
    recording: LlmAdapter = _RecordingAdapter(adapter, llm_calls, persistence)
    state = resume.state if resume is not None else initial_state()
    run_phase_tick = tick_runner or _benchmark_tick_runner()
    seat_failure_limit = (
        persistence.settings if persistence is not None and persistence.settings else get_settings()
    ).padrino_llm_seat_failure_limit
    # Consecutive provider-failure coercions per seat (benchmark ticks only: the human
    # lane's tick returns plain dicts, so human seats are never counted).
    seat_failure_streaks: dict[str, int] = {}

    game_ctx_keys = ("game_id", "ruleset_id")
    structlog.contextvars.bind_contextvars(
        game_id=config.game_id,
        ruleset_id=config.ruleset_id,
    )
    _logger.info(
        EVENT_GAME_STARTED,
        ranked=ranked,
        timeout_s=phase_timeout_s,
    )

    async def emit_and_persist(
        body: dict[str, Any],
        game_state: GameState,
        *,
        day_terminated: int | None = None,
    ) -> GameState:
        next_state = _emit(body, game_state, event_log)
        if persistence is not None:
            stored = event_log.events[-1]
            event_type = stored.body["event_type"]
            if event_type == "GameTerminated":
                assert day_terminated is not None
                await _persist_terminated_event(
                    persistence, stored, next_state, ranked, day_terminated
                )
            elif event_type == "RolesAssigned":
                await _persist_roles_assigned(persistence, stored)
            else:
                await _persist_stored_event(persistence, stored)
        return next_state

    async def persist_pending_events(log_before: int) -> None:
        if persistence is None:
            return
        await _persist_pending_event_rows(persistence, event_log, log_before)

    async def snapshot_phase(game_state: GameState, phase_id: str) -> None:
        if phase_snapshot is not None:
            await phase_snapshot(game_state, event_log, phase_id)

    if resume is None:
        # GameCreated
        state = await emit_and_persist(
            {
                "event_type": "GameCreated",
                "phase": "SETUP",
                "visibility": "SYSTEM",
                "actor_player_id": None,
                "payload": {
                    "ruleset_id": config.ruleset_id,
                    "game_id": config.game_id,
                    "game_seed": config.game_seed,
                    "player_count": ruleset.PLAYER_COUNT,
                },
            },
            state,
        )

        seats = assign_roles(config.game_seed, ruleset)
        roles_payload: dict[str, Any] = {
            "assignments": [
                {
                    "public_player_id": s.public_player_id,
                    "seat_index": s.seat_index,
                    "role": s.role.value,
                    "faction": s.faction.value,
                }
                for s in seats
            ],
        }
        seat_ids = [s.public_player_id for s in seats]
        seat_names = config.seat_names
        if (
            seat_names is None
            and config.auto_seat_names
            and getattr(ruleset, "AUTO_SEAT_NAMES", False)
        ):
            seat_names = random_seat_names(config.game_seed, seat_ids)
        if seat_names is not None:
            roles_payload["seat_names"] = validate_seat_names(seat_names, seat_ids)
        state = await emit_and_persist(
            {
                "event_type": "RolesAssigned",
                "phase": "SETUP",
                "visibility": "SYSTEM",
                "actor_player_id": None,
                "payload": roles_payload,
            },
            state,
        )

        current_phase = next_phase(state.current_phase, ruleset)
        phase_started_from_resume = False
    else:
        current_phase, phase_started_from_resume = _resume_phase(state, event_log, ruleset)

    try:
        while True:
            if current_phase.kind is PhaseKind.TERMINAL:
                state = await emit_and_persist(
                    {
                        "event_type": "GameTerminated",
                        "phase": "TERMINAL",
                        "visibility": "PUBLIC",
                        "actor_player_id": None,
                        "payload": {
                            "winner": "DRAW",
                            "reason": REASON_MAX_DAYS_REACHED,
                        },
                    },
                    state,
                    day_terminated=current_phase.day,
                )
                break

            phase_id = format_phase_id(current_phase)
            structlog.contextvars.bind_contextvars(phase_id=phase_id)
            with time_phase(config.ruleset_id, current_phase.kind.value):
                if phase_started_from_resume:
                    phase_started_from_resume = False
                else:
                    state = await emit_and_persist(
                        {
                            "event_type": "PhaseStarted",
                            "phase": phase_id,
                            "visibility": "SYSTEM",
                            "actor_player_id": None,
                            "payload": {
                                "phase_kind": current_phase.kind.value,
                                "day": current_phase.day,
                                "round": current_phase.round,
                            },
                        },
                        state,
                    )
                    _logger.info(
                        EVENT_PHASE_STARTED,
                        phase_kind=current_phase.kind.value,
                        day=current_phase.day,
                        round=current_phase.round,
                    )
                await snapshot_phase(state, phase_id)

                eligible = _eligible_seats(state)
                responses: dict[str, AgentResponse] = {}
                if eligible:
                    log_before = len(event_log.events)
                    responses = await run_phase_tick(
                        state,
                        event_log,
                        eligible,
                        recording,
                        ruleset,
                        ranked,
                        phase_timeout_s,
                    )
                    # run_tick appends failure events (ActionTimedOut / OutputInvalid)
                    # directly to event_log without folding through emit_and_persist;
                    # mirror them to the DB now so the persisted chain stays complete.
                    await persist_pending_events(log_before)
                    await snapshot_phase(state, phase_id)
                    if isinstance(responses, TickResponses) and seat_failure_limit > 0:
                        for seat in eligible:
                            seat_id = seat.public_player_id
                            if seat_id in responses.provider_failures:
                                seat_failure_streaks[seat_id] = (
                                    seat_failure_streaks.get(seat_id, 0) + 1
                                )
                            else:
                                seat_failure_streaks.pop(seat_id, None)
                            if seat_failure_streaks.get(seat_id, 0) >= seat_failure_limit:
                                _logger.error(
                                    "game.seat_unresponsive",
                                    seat=seat_id,
                                    consecutive_failures=seat_failure_streaks[seat_id],
                                )
                                raise ProviderNoContestError(
                                    reason="seat_unresponsive", seat=seat_id
                                )

                # Resolve against the pre-submission state: folding ProtectSubmitted
                # sets ``last_protected_target`` to tonight's target, which would
                # make the resolver reject every Doctor protect as a repeat.
                resolution_state = state
                for seat in eligible:
                    response = responses.get(seat.public_player_id)
                    if response is None:
                        continue
                    for body in _submission_events_for(
                        seat,
                        response,
                        current_phase.kind,
                        phase_id,
                        current_phase.round,
                    ):
                        state = await emit_and_persist(body, state)

                if current_phase.kind is PhaseKind.DAY_VOTE:
                    for body in _resolve_day_vote_events(
                        state, responses, phase_id, reveal_role_on_death
                    ):
                        state = await emit_and_persist(body, state)
                elif current_phase.kind is PhaseKind.DAY_NOMINATION:
                    for body in _resolve_nomination_events(
                        state, responses, phase_id, nomination_threshold
                    ):
                        state = await emit_and_persist(body, state)
                elif current_phase.kind is PhaseKind.DAY_TRIAL_VOTE:
                    for body in _resolve_trial_events(
                        state, responses, phase_id, reveal_role_on_death
                    ):
                        state = await emit_and_persist(body, state)
                elif current_phase.kind is PhaseKind.NIGHT_ACTIONS:
                    for body in _resolve_night_events(
                        resolution_state, responses, phase_id, reveal_role_on_death
                    ):
                        state = await emit_and_persist(body, state)

                state = await emit_and_persist(
                    {
                        "event_type": "PhaseResolved",
                        "phase": phase_id,
                        "visibility": "SYSTEM",
                        "actor_player_id": None,
                        "payload": {"resolved_phase": phase_id},
                    },
                    state,
                )
                await snapshot_phase(state, phase_id)
                _logger.info(EVENT_PHASE_RESOLVED)

            win = check_win(state, ruleset)
            if win is not None:
                state = await emit_and_persist(
                    {
                        "event_type": "GameTerminated",
                        "phase": phase_id,
                        "visibility": "PUBLIC",
                        "actor_player_id": None,
                        "payload": {"winner": win.winner, "reason": win.reason},
                    },
                    state,
                    day_terminated=current_phase.day,
                )
                break

            current_phase = next_phase_for_state(state, ruleset)
            await asyncio.sleep(0)

        _logger.info(
            EVENT_GAME_COMPLETED,
            winner=state.terminal_result,
            reason=state.terminal_reason,
        )
        record_game_completed(
            outcome=state.terminal_result or "UNKNOWN",
            ruleset=config.ruleset_id,
        )

        audit_report = audit_ranked_observations(event_log, state.seats)
        _logger.info(
            EVENT_PRIVACY_AUDIT_COMPLETED,
            finding_count=audit_report.finding_count,
        )
        if audit_report.finding_count > 0:
            _logger.info(
                EVENT_PRIVACY_AUDIT_LEAK_DETECTED,
                finding_count=audit_report.finding_count,
            )
    finally:
        structlog.contextvars.unbind_contextvars(*game_ctx_keys, "phase_id")

    return GameOutcome(
        final_state=state,
        event_log=event_log,
        llm_calls=tuple(llm_calls),
    )


async def run_game(
    config: GameConfig,
    adapter: LlmAdapter,
    ranked: bool,
    *,
    persistence: GamePersistence | None = None,
    resume: GameResume | None = None,
) -> GameOutcome:
    """Run a benchmark game with the standard tick barrier.

    This preserves the historical public runner API used by gauntlets,
    scheduler jobs, and tests. Human-lane games call :func:`drive_game_loop`
    with their own tick runner instead of using this benchmark shortcut.
    """
    effective_resume = resume
    if effective_resume is None and persistence is not None:
        effective_resume = persistence.resume
    return await drive_game_loop(
        config,
        adapter,
        ranked,
        persistence=persistence,
        resume=effective_resume,
    )


__all__ = [
    "CAUSE_DAY_VOTE",
    "CAUSE_NIGHT_KILL",
    "MAFIA_CHANNEL_ID",
    "PERSISTENCE_SLACK_S",
    "GameConfig",
    "GameOutcome",
    "GamePersistence",
    "GameResume",
    "PhaseSnapshotHook",
    "RulesSnapshotMismatchError",
    "TickRunner",
    "drive_game_loop",
    "effective_phase_timeout_s",
    "run_game",
]
