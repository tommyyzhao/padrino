"""Fail RUNNING games whose worker died: no GameTerminated event and no live lease.

Dry-run by default. A game is an orphan only if it is RUNNING, has zero
``GameTerminated`` events, its lease is absent or expired at ``now``, and it has
been quiet for ``stale_minutes``. Showcase games hold no lease, so the quiet
window is their only liveness signal: every persisted event (one per phase or
action) is the heartbeat, and the last event's ``created_at`` (``Game.created_at``
when there is none) must be older than the window. Keep the window above the
longest legitimate gap between events (a slow reasoning-model phase).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from padrino.db.game_status import GAME_STATUS_RUNNING
from padrino.db.models import Game, GameEvent
from padrino.db.repositories import games as games_repo

ORPHANED_REASON = "orphaned"
DEFAULT_STALE_MINUTES = 60


@dataclass(frozen=True)
class OrphanReport:
    game_id: uuid.UUID
    created_at: datetime | None
    last_event_type: str | None


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


async def find_orphans(
    session: AsyncSession, *, now: datetime, stale_minutes: int = DEFAULT_STALE_MINUTES
) -> list[OrphanReport]:
    """Return RUNNING games with no GameTerminated, no live lease, and no recent event."""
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
    quiet_before = cutoff - timedelta(minutes=stale_minutes)
    orphans: list[OrphanReport] = []
    for game in rows:
        expires_at = game.lease_expires_at
        if expires_at is not None and _aware(expires_at) > cutoff:
            continue
        last = (
            await session.execute(
                select(GameEvent.event_type, GameEvent.created_at)
                .where(GameEvent.game_id == game.id)
                .order_by(GameEvent.sequence.desc())
                .limit(1)
            )
        ).first()
        last_type = None if last is None else last[0]
        last_activity = last[1] if last is not None else game.created_at
        if last_activity is not None and _aware(last_activity) > quiet_before:
            continue
        orphans.append(OrphanReport(game.id, game.created_at, last_type))
    return orphans


async def reap_orphans(
    session: AsyncSession,
    *,
    now: datetime,
    apply: bool,
    stale_minutes: int = DEFAULT_STALE_MINUTES,
) -> list[OrphanReport]:
    """List orphans; with ``apply`` also mark each FAILED with reason ``orphaned``."""
    orphans = await find_orphans(session, now=now, stale_minutes=stale_minutes)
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
