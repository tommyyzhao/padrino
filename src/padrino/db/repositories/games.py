"""CRUD helpers for :class:`padrino.db.models.Game` and game seats."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from padrino.db.game_status import (
    GAME_STATUS_CREATED,
    GAME_STATUS_FAILED,
    GAME_STATUS_RUNNING,
    is_terminal_game_status,
)
from padrino.db.models import Game, GameSeat
from padrino.db.rules_snapshots import RulesSnapshotJson, resolve_rules_snapshot_pair


def _aware(dt: datetime) -> datetime:
    """Treat SQLite's naive datetime reads as UTC for cross-dialect lease checks."""
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


async def create(
    session: AsyncSession,
    *,
    ruleset_id: str,
    game_seed: str,
    status: str = GAME_STATUS_CREATED,
    gauntlet_id: uuid.UUID | None = None,
    pair_id: uuid.UUID | None = None,
    pair_leg: int | None = None,
    rules_snapshot_json: RulesSnapshotJson | None = None,
    rules_snapshot_hash: str | None = None,
) -> Game:
    snapshot_json, snapshot_hash = resolve_rules_snapshot_pair(
        ruleset_id=ruleset_id,
        rules_snapshot_json=rules_snapshot_json,
        rules_snapshot_hash=rules_snapshot_hash,
    )
    obj = Game(
        gauntlet_id=gauntlet_id,
        pair_id=pair_id,
        pair_leg=pair_leg,
        ruleset_id=ruleset_id,
        game_seed=game_seed,
        status=status,
        rules_snapshot_json=snapshot_json,
        rules_snapshot_hash=snapshot_hash,
    )
    session.add(obj)
    await session.flush()
    return obj


async def get(session: AsyncSession, game_id: uuid.UUID) -> Game | None:
    return await session.get(Game, game_id)


async def claim_oldest_pending_game(
    session: AsyncSession,
    *,
    now: datetime,
    lease_ttl: timedelta,
    worker_id: str,
) -> Game | None:
    """Claim the oldest runnable game row for one worker.

    Eligible games are newly-created games, expired running games, and running
    rows whose expired lease has already been cleared by ``reset_stale_games``.
    PostgreSQL uses ``FOR UPDATE SKIP LOCKED``; SQLite omits it because the
    supported deployment is single-writer.
    """
    stmt = (
        select(Game)
        .where(
            or_(
                Game.status == GAME_STATUS_CREATED,
                and_(
                    Game.status == GAME_STATUS_RUNNING,
                    or_(
                        Game.lease_expires_at <= now,
                        and_(Game.lease_expires_at.is_(None), Game.leased_by.is_(None)),
                    ),
                ),
            )
        )
        .order_by(Game.created_at, Game.id)
        .limit(1)
    )
    if session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update(skip_locked=True)
    game = (await session.execute(stmt)).scalars().first()
    if game is None:
        return None
    game.status = GAME_STATUS_RUNNING
    game.leased_by = worker_id
    game.lease_expires_at = now + lease_ttl
    game.attempt_count = (game.attempt_count or 0) + 1
    await session.flush()
    return game


async def lease_game_for_worker(
    session: AsyncSession,
    game_id: uuid.UUID,
    *,
    now: datetime,
    lease_ttl: timedelta,
    worker_id: str,
) -> Game | None:
    """Claim or refresh one specific runnable game for ``worker_id``."""
    stmt = select(Game).where(Game.id == game_id).limit(1)
    if session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update()
    game = (await session.execute(stmt)).scalars().first()
    if game is None or is_terminal_game_status(game.status):
        return None
    if game.status not in (GAME_STATUS_CREATED, GAME_STATUS_RUNNING):
        return None
    expires_at = game.lease_expires_at
    held_by_other = game.leased_by is not None and game.leased_by != worker_id
    if held_by_other and (expires_at is None or _aware(expires_at) > _aware(now)):
        return None
    game.status = GAME_STATUS_RUNNING
    game.leased_by = worker_id
    game.lease_expires_at = now + lease_ttl
    game.attempt_count = (game.attempt_count or 0) + 1
    await session.flush()
    return game


async def list_(
    session: AsyncSession,
    *,
    status: str | None = None,
    gauntlet_id: uuid.UUID | None = None,
    ruleset_id: str | None = None,
) -> list[Game]:
    stmt = select(Game)
    if status is not None:
        stmt = stmt.where(Game.status == status)
    if gauntlet_id is not None:
        stmt = stmt.where(Game.gauntlet_id == gauntlet_id)
    if ruleset_id is not None:
        stmt = stmt.where(Game.ruleset_id == ruleset_id)
    stmt = stmt.order_by(Game.id)
    result = await session.execute(stmt)
    return list(result.scalars())


async def list_by_gauntlet(
    session: AsyncSession,
    gauntlet_id: uuid.UUID,
) -> list[Game]:
    stmt = select(Game).where(Game.gauntlet_id == gauntlet_id).order_by(Game.id)
    result = await session.execute(stmt)
    return list(result.scalars())


async def reset_stale_games(
    session: AsyncSession,
    *,
    now: datetime,
) -> list[uuid.UUID]:
    """Clear expired leases on RUNNING games and return their ids."""
    stmt = (
        select(Game)
        .where(Game.status == GAME_STATUS_RUNNING, Game.lease_expires_at.is_not(None))
        .order_by(Game.created_at, Game.id)
    )
    rows = list((await session.execute(stmt)).scalars().all())
    reset: list[uuid.UUID] = []
    cutoff = _aware(now)
    for game in rows:
        expires_at = game.lease_expires_at
        if expires_at is not None and _aware(expires_at) <= cutoff:
            game.leased_by = None
            game.lease_expires_at = None
            reset.append(game.id)
    if reset:
        await session.flush()
    return reset


async def update_status(
    session: AsyncSession,
    game_id: uuid.UUID,
    *,
    status: str,
    terminal_result: dict[str, Any] | None = None,
    current_phase: str | None = None,
    event_hash_head: str | None = None,
    started_at: datetime | None = None,
    completed_at: datetime | None = None,
    stamp_completed_at: bool = False,
) -> Game | None:
    game = await session.get(Game, game_id)
    if game is None:
        return None
    game.status = status
    if terminal_result is not None:
        game.terminal_result = terminal_result
    if current_phase is not None:
        game.current_phase = current_phase
    if event_hash_head is not None:
        game.event_hash_head = event_hash_head
    if started_at is not None:
        game.started_at = started_at
    if completed_at is not None:
        game.completed_at = completed_at
    elif stamp_completed_at:
        game.completed_at = datetime.now(UTC)
    await session.flush()
    return game


async def mark_failed(
    session: AsyncSession,
    game_id: uuid.UUID,
    *,
    completed_at: datetime,
    last_error: str | None = None,
    last_error_kind: str | None = None,
) -> Game | None:
    """Mark a child game as terminally failed without a terminal result."""
    game = await session.get(Game, game_id)
    if game is None:
        return None
    game.status = GAME_STATUS_FAILED
    game.terminal_result = None
    game.completed_at = completed_at
    game.last_error = last_error
    game.last_error_kind = last_error_kind
    await session.flush()
    return game


async def add_seat(
    session: AsyncSession,
    *,
    game_id: uuid.UUID,
    public_player_id: str,
    seat_index: int,
    agent_build_id: uuid.UUID,
    role: str,
    faction: str,
    alive: bool = True,
    params_sent: dict[str, Any] | None = None,
    reasoning_effort: str | None = None,
) -> GameSeat:
    seat = GameSeat(
        game_id=game_id,
        public_player_id=public_player_id,
        seat_index=seat_index,
        agent_build_id=agent_build_id,
        role=role,
        faction=faction,
        alive=alive,
        params_sent=params_sent,
        reasoning_effort=reasoning_effort,
    )
    session.add(seat)
    await session.flush()
    return seat


async def set_seat_served_model(
    session: AsyncSession, *, game_id: uuid.UUID, public_player_id: str, served_model: str
) -> None:
    """Record the model the gateway reported serving a seat (first report wins)."""
    await session.execute(
        update(GameSeat)
        .where(
            GameSeat.game_id == game_id,
            GameSeat.public_player_id == public_player_id,
            GameSeat.served_model.is_(None),
        )
        .values(served_model=served_model)
    )


async def mark_seat_eliminated(
    session: AsyncSession, *, game_id: uuid.UUID, public_player_id: str, phase: str
) -> None:
    """Mirror a ``PlayerEliminated`` event onto the seat row (first death wins)."""
    await session.execute(
        update(GameSeat)
        .where(
            GameSeat.game_id == game_id,
            GameSeat.public_player_id == public_player_id,
            GameSeat.death_phase.is_(None),
        )
        .values(alive=False, death_phase=phase)
    )


async def list_seats(
    session: AsyncSession,
    game_id: uuid.UUID,
) -> list[GameSeat]:
    stmt = select(GameSeat).where(GameSeat.game_id == game_id).order_by(GameSeat.seat_index)
    result = await session.execute(stmt)
    return list(result.scalars())
