"""Orphan reaper: RUNNING games with no GameTerminated and no live lease."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from padrino.db.game_status import GAME_STATUS_FAILED, GAME_STATUS_RUNNING
from padrino.db.models import Game, GameEvent
from padrino.db.repositories import games
from padrino.ops.reap_orphans import ORPHANED_REASON, reap_orphans

_NOW = datetime(2026, 11, 17, 12, tzinfo=UTC)


async def _running_game(
    session: AsyncSession,
    seed: str,
    *,
    lease_expires_at: datetime | None = None,
    terminated: bool = False,
    last_event_age: timedelta | None = None,
) -> Game:
    game = await games.create(
        session, ruleset_id="mini7_v1", game_seed=seed, status=GAME_STATUS_RUNNING
    )
    # Quiet by default (no events, created long ago); pass last_event_age for a live one.
    game.created_at = _NOW - timedelta(hours=3)
    game.leased_by = "worker-x" if lease_expires_at is not None else None
    game.lease_expires_at = lease_expires_at
    if terminated:
        session.add(
            GameEvent(
                game_id=game.id,
                sequence=1,
                event_type="GameTerminated",
                phase="END",
                visibility="public",
                payload={},
                prev_event_hash="0" * 64,
                event_hash="1" * 64,
            )
        )
    if last_event_age is not None:
        session.add(
            GameEvent(
                game_id=game.id,
                sequence=2,
                event_type="PhaseStarted",
                phase="DAY_1_DISCUSSION",
                visibility="public",
                payload={},
                prev_event_hash="0" * 64,
                event_hash="2" * 64,
                created_at=_NOW - last_event_age,
            )
        )
    await session.flush()
    return game


async def test_reap_orphans_dry_run_lists_without_changing_rows(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session, session.begin():
        orphan = await _running_game(session, "orphan-no-lease")
        orphan_id = orphan.id

    async with session_factory() as session, session.begin():
        found = await reap_orphans(session, now=_NOW, apply=False)

    assert [report.game_id for report in found] == [orphan_id]

    async with session_factory() as session:
        game = await games.get(session, orphan_id)
        assert game is not None
        assert game.status == GAME_STATUS_RUNNING


async def test_reap_orphans_apply_marks_failed_with_reason(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session, session.begin():
        expired = await _running_game(
            session, "orphan-expired", lease_expires_at=_NOW - timedelta(seconds=1)
        )
        expired_id = expired.id

    async with session_factory() as session, session.begin():
        reaped = await reap_orphans(session, now=_NOW, apply=True)

    assert [report.game_id for report in reaped] == [expired_id]

    async with session_factory() as session:
        game = await games.get(session, expired_id)
        assert game is not None
        assert game.status == GAME_STATUS_FAILED
        assert game.last_error_kind == ORPHANED_REASON
        assert game.completed_at is not None


async def test_live_lease_is_not_reaped(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session, session.begin():
        live = await _running_game(
            session, "live-lease", lease_expires_at=_NOW + timedelta(seconds=30)
        )
        live_id = live.id

    async with session_factory() as session, session.begin():
        found = await reap_orphans(session, now=_NOW, apply=True)

    assert found == []
    async with session_factory() as session:
        game = await games.get(session, live_id)
        assert game is not None
        assert game.status == GAME_STATUS_RUNNING


async def test_game_with_terminated_event_is_not_reaped(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session, session.begin():
        done = await _running_game(session, "terminated", terminated=True)
        done_id = done.id

    async with session_factory() as session, session.begin():
        found = await reap_orphans(session, now=_NOW, apply=True)

    assert found == []
    async with session_factory() as session:
        game = await games.get(session, done_id)
        assert game is not None
        assert game.status == GAME_STATUS_RUNNING
        rows = (await session.execute(select(GameEvent).where(GameEvent.game_id == done_id))).all()
        assert len(rows) == 1


async def test_fresh_running_game_without_lease_is_not_reaped(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """A showcase game holds no lease; its recent events are the only liveness signal."""
    async with session_factory() as session, session.begin():
        live = await _running_game(session, "showcase-live", last_event_age=timedelta(minutes=5))
        stale = await _running_game(session, "showcase-dead", last_event_age=timedelta(hours=2))
        live_id, stale_id = live.id, stale.id

    async with session_factory() as session, session.begin():
        found = await reap_orphans(session, now=_NOW, apply=True)

    assert [report.game_id for report in found] == [stale_id]
    async with session_factory() as session:
        live_game = await games.get(session, live_id)
        assert live_game is not None
        assert live_game.status == GAME_STATUS_RUNNING

    async with session_factory() as session, session.begin():
        assert [r.game_id for r in await reap_orphans(session, now=_NOW, apply=False)] == []
        wide = await reap_orphans(session, now=_NOW, apply=False, stale_minutes=1)
        assert [r.game_id for r in wide] == [live_id]
