"""Persistent reporting-name assignment backed by the ``reporting_names`` table.

A name is proposed once per canonical model key, written, and never changed.
Concurrent writers race on the unique ``canonical_key`` constraint; the loser
re-reads the winner's row instead of inventing a second name.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import sqlalchemy as sa
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from padrino.reporting.names import load_assignments, load_pool, propose_name

# Core table so ``sa.Uuid`` binds natively on both SQLite and Postgres.
_reporting_names = sa.Table(
    "reporting_names",
    sa.MetaData(),
    sa.Column("id", sa.Uuid(), primary_key=True),
    sa.Column("canonical_key", sa.String(), nullable=False, unique=True),
    sa.Column("reporting_name", sa.String(), nullable=False, unique=True),
    sa.Column("model_config_id", sa.Uuid()),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
)


async def _stored_name(engine: AsyncEngine, canonical_key: str) -> str | None:
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT reporting_name FROM reporting_names WHERE canonical_key = :key"),
                {"key": canonical_key},
            )
        ).first()
    return None if row is None else str(row[0])


async def _name_owner(engine: AsyncEngine, name: str) -> str | None:
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT canonical_key FROM reporting_names WHERE reporting_name = :name"),
                {"name": name},
            )
        ).first()
    return None if row is None else str(row[0])


async def _store(engine: AsyncEngine, canonical_key: str, name: str) -> str:
    """Insert ``canonical_key -> name``; return the stored name, which wins any race."""
    try:
        async with engine.begin() as conn:
            await conn.execute(
                sa.insert(_reporting_names).values(
                    id=uuid.uuid4(),
                    canonical_key=canonical_key,
                    reporting_name=name,
                    created_at=datetime.now(UTC),
                )
            )
    except IntegrityError:
        # Lost a race on canonical_key or reporting_name; the stored row is authoritative.
        winner = await _stored_name(engine, canonical_key)
        if winner is None:
            owner = await _name_owner(engine, name)
            raise ValueError(
                f"reporting name {name!r} for {canonical_key!r} is already held by {owner!r}"
            ) from None
        return winner
    return name


async def assign_reporting_name(engine: AsyncEngine, canonical_key: str) -> str:
    """Return the name for ``canonical_key``: committed YAML first, then DB, else propose."""
    committed = load_assignments().get(canonical_key)
    if committed is not None:
        stored = await _store(engine, canonical_key, committed)
        if stored != committed:
            raise ValueError(f"DB holds {stored!r} for {canonical_key!r}; YAML says {committed!r}")
        return committed

    existing = await _stored_name(engine, canonical_key)
    if existing is not None:
        return existing

    async with engine.connect() as conn:
        taken = {
            str(row[0])
            for row in (
                await conn.execute(text("SELECT reporting_name FROM reporting_names"))
            ).all()
        }
    # Names committed to other models are reserved even before their rows exist, so a new
    # model never takes a name a YAML-committed model will need.
    taken |= set(load_assignments().values())
    return await _store(
        engine, canonical_key, propose_name(canonical_key, load_pool(), taken=taken)
    )


async def list_reporting_names(engine: AsyncEngine) -> list[tuple[str, str]]:
    """Return ``(canonical_key, reporting_name)`` pairs sorted by key."""
    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT canonical_key, reporting_name FROM reporting_names ORDER BY canonical_key"
                )
            )
        ).all()
    return [(str(key), str(name)) for key, name in rows]
