"""Batch ingest: copies rows, is idempotent, and can mark a batch invalid for stats."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path

import sqlalchemy as sa

from padrino.bootstrap import _run_migrations
from padrino.db.base import create_engine, create_session_factory
from padrino.db.game_status import GAME_STATUS_COMPLETED, GAME_STATUS_CREATED
from padrino.db.models import GameEvent
from padrino.db.repositories import games
from padrino.ops.ingest import ingest


async def _source_with_game(path: Path) -> str:
    url = f"sqlite+aiosqlite:///{path}"
    await asyncio.to_thread(_run_migrations, url)
    engine = create_engine(url)
    try:
        factory = create_session_factory(engine)
        async with factory() as session, session.begin():
            await games.create(
                session, ruleset_id="mini7_v1", game_seed="ingest-1", status=GAME_STATUS_CREATED
            )
    finally:
        await engine.dispose()
    return url


async def test_ingest_is_idempotent(tmp_path: Path) -> None:
    src = await _source_with_game(tmp_path / "batch.db")
    dst = f"sqlite+aiosqlite:///{tmp_path / 'central.db'}"

    first = await ingest(src, dst)
    second = await ingest(src, dst)

    games_first = next(c for c in first if c.table == "games")
    assert games_first.source_rows == 1
    assert games_first.inserted == 1
    assert all(c.inserted == 0 for c in second)

    engine = create_engine(dst)
    try:
        async with engine.connect() as conn:
            count = (await conn.execute(sa.text("SELECT count(*) FROM games"))).scalar_one()
    finally:
        await engine.dispose()
    assert count == 1


async def _batch_with_games(path: Path) -> str:
    """Batch DB holding one game of each validity kind."""
    url = f"sqlite+aiosqlite:///{path}"
    await asyncio.to_thread(_run_migrations, url)
    engine = create_engine(url)
    try:
        factory = create_session_factory(engine)
        async with factory() as session, session.begin():
            done = await games.create(
                session, ruleset_id="mini7_v1", game_seed="ok", status=GAME_STATUS_COMPLETED
            )
            done.completed_at = datetime.now(UTC)
            session.add(
                GameEvent(
                    game_id=done.id,
                    sequence=1,
                    event_type="GameTerminated",
                    phase="END",
                    visibility="PUBLIC",
                    payload={"winner": "TOWN", "reason": "x"},
                    prev_event_hash="0" * 64,
                    event_hash="1" * 64,
                )
            )
            await games.create(
                session, ruleset_id="mini7_v1", game_seed="no-end", status=GAME_STATUS_COMPLETED
            )
            failed = await games.create(
                session, ruleset_id="mini7_v1", game_seed="orphan", status="FAILED"
            )
            failed.last_error_kind = "seat_unresponsive"
            await games.create(
                session, ruleset_id="mini7_v1", game_seed="running", status="RUNNING"
            )
    finally:
        await engine.dispose()
    return url


async def test_validity_rule_per_game_kind(tmp_path: Path) -> None:
    src = await _batch_with_games(tmp_path / "batch-001.db")
    dst = f"sqlite+aiosqlite:///{tmp_path / 'central.db'}"

    await ingest(src, dst)

    engine = create_engine(dst)
    try:
        async with engine.connect() as conn:
            rows = (
                await conn.execute(
                    sa.text(
                        "SELECT game_seed AS seed, valid_for_stats, valid_for_stats_reason"
                        " FROM games"
                    )
                )
            ).all()
    finally:
        await engine.dispose()
    by_seed = {row.seed: row for row in rows}
    assert by_seed["ok"].valid_for_stats in (1, True)
    assert by_seed["ok"].valid_for_stats_reason is None
    assert by_seed["no-end"].valid_for_stats in (0, False)
    assert by_seed["no-end"].valid_for_stats_reason == "no_terminal_event"
    assert by_seed["orphan"].valid_for_stats in (0, False)
    assert by_seed["orphan"].valid_for_stats_reason == "seat_unresponsive"
    assert by_seed["running"].valid_for_stats in (0, False)
    assert by_seed["running"].valid_for_stats_reason == "status:running"


async def test_batch_invalid_reason_applies_to_completed_games_with_terminal(
    tmp_path: Path,
) -> None:
    src = await _batch_with_games(tmp_path / "batch-002.db")
    dst = f"sqlite+aiosqlite:///{tmp_path / 'central.db'}"

    await ingest(src, dst, invalid_reason="batch-002 no working Doctor")

    engine = create_engine(dst)
    try:
        async with engine.connect() as conn:
            ok = (
                await conn.execute(
                    sa.text(
                        "SELECT valid_for_stats, valid_for_stats_reason FROM games"
                        " WHERE game_seed = 'ok'"
                    )
                )
            ).one()
    finally:
        await engine.dispose()
    assert ok.valid_for_stats in (0, False)
    assert ok.valid_for_stats_reason == "batch-002 no working Doctor"
