"""Fail RUNNING games whose worker died: no GameTerminated event and no live lease.

Dry-run by default. A game is an orphan only if it is RUNNING, has zero
``GameTerminated`` events, and its lease is absent or expired at ``now``.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from padrino.db.game_status import GAME_STATUS_RUNNING
from padrino.db.models import Game, GameEvent
from padrino.db.repositories import games as games_repo

ORPHANED_REASON = "orphaned"


@dataclass(frozen=True)
class OrphanReport:
    game_id: uuid.UUID
    created_at: datetime | None
    last_event_type: str | None


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


async def find_orphans(session: AsyncSession, *, now: datetime) -> list[OrphanReport]:
    """Return RUNNING games with no GameTerminated event and no live lease."""
    terminated = (
        select(GameEvent.game_id)
        .where(GameEvent.event_type == "GameTerminated")
        .distinct()
        .scalar_subquery()
    )
    rows = (
        (
            await session.execute(
                select(Game)
                .where(Game.status == GAME_STATUS_RUNNING, Game.id.not_in(terminated))
                .order_by(Game.created_at, Game.id)
            )
        )
        .scalars()
        .all()
    )
    cutoff = _aware(now)
    orphans: list[OrphanReport] = []
    for game in rows:
        expires_at = game.lease_expires_at
        if expires_at is not None and _aware(expires_at) > cutoff:
            continue
        last_type = (
            await session.execute(
                select(GameEvent.event_type)
                .where(GameEvent.game_id == game.id)
                .order_by(GameEvent.sequence.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        orphans.append(OrphanReport(game.id, game.created_at, last_type))
    return orphans


async def reap_orphans(session: AsyncSession, *, now: datetime, apply: bool) -> list[OrphanReport]:
    """List orphans; with ``apply`` also mark each FAILED with reason ``orphaned``."""
    orphans = await find_orphans(session, now=now)
    if apply:
        for report in orphans:
            await games_repo.mark_failed(
                session,
                report.game_id,
                completed_at=now,
                last_error=ORPHANED_REASON,
                last_error_kind=ORPHANED_REASON,
            )
    return orphans
