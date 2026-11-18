"""Copy a batch DB into the central ledger DB, idempotently.

Tables and columns are reflected on both sides, so columns a batch predates
(the 0076 ledger columns) take destination defaults. Rows are keyed on primary
key: a row already in the destination is skipped, so re-running is a no-op.
The copy is one destination transaction; a missing source row after copy raises
and rolls the whole batch back.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from padrino.bootstrap import _run_migrations
from padrino.db.base import create_engine
from padrino.db.game_status import GAME_STATUS_COMPLETED
from padrino.reporting.names import canonical_model_key
from padrino.reporting.registry import assign_reporting_name

_BATCH = 500
_SKIP_TABLES = frozenset({"alembic_version"})
# Seeded with random uuid4 ids per DB (0005_seed_canonical_prompts), so the same
# canonical row has different PKs across batches. Dedupe on the natural key, then
# remap PKs and every FK that references the table. ``reporting_names`` is keyed the
# same way: every batch DB mints its own row ids for the same canonical_key.
_NATURAL_KEYS: dict[str, tuple[str, ...]] = {
    "prompt_versions": ("prompt_hash",),
    "reporting_names": ("canonical_key",),
}


@dataclass(frozen=True)
class TableCount:
    table: str
    source_rows: int
    inserted: int
    matched: int


async def _reflect(engine: AsyncEngine) -> sa.MetaData:
    md = sa.MetaData()
    async with engine.connect() as conn:
        await conn.run_sync(md.reflect)
    return md


async def ingest(
    src_url: str,
    dst_url: str,
    *,
    invalid_reason: str | None = None,
    revalidate: bool = False,
) -> list[TableCount]:
    """Copy every shared table from ``src_url`` into ``dst_url``.

    ``invalid_reason`` marks every copied game ``valid_for_stats=false`` with that
    reason (used for batches that must not feed play statistics). Validity is monotonic:
    a game already invalid stays invalid unless ``revalidate`` is set.
    """
    if src_url == dst_url:
        raise ValueError("source and destination must differ")
    src = create_engine(src_url)
    dst = create_engine(dst_url)
    try:
        await asyncio.to_thread(_run_migrations, dst_url)
        src_md = await _reflect(src)
        dst_md = await _reflect(dst)
        counts: list[TableCount] = []
        copied_games: set[Any] = set()
        remap: dict[tuple[str, Any], Any] = {}

        async with dst.begin() as dconn:
            for table in dst_md.sorted_tables:
                name = table.name
                if name in _SKIP_TABLES or name not in src_md.tables:
                    continue
                src_t = src_md.tables[name]
                cols = [c.name for c in src_t.columns if c.name in table.c]
                pk = [c.name for c in table.primary_key.columns]
                if not set(pk) <= set(cols):
                    raise ValueError(f"{name}: source lacks primary key columns {pk}")

                existing: set[tuple[Any, ...]] = set(
                    (await dconn.execute(sa.select(*(table.c[k] for k in pk)))).tuples().all()
                )
                natural = _NATURAL_KEYS.get(name, ())
                by_natural: dict[tuple[Any, ...], Any] = {}
                if natural:
                    nk_rows = await dconn.execute(
                        sa.select(table.c[pk[0]], *(table.c[k] for k in natural))
                    )
                    by_natural = {tuple(row[1:]): row[0] for row in nk_rows.tuples()}
                ref_cols = [
                    (fk.parent.name, fk.column.table.name)
                    for fk in src_t.foreign_keys
                    if fk.column.table.name in _NATURAL_KEYS
                ]
                name_owner: dict[Any, Any] = {}
                if name == "reporting_names":
                    name_owner = {
                        r[0]: r[1]
                        for r in (
                            await dconn.execute(
                                sa.select(table.c.reporting_name, table.c.canonical_key)
                            )
                        ).tuples()
                    }
                src_pks: set[tuple[Any, ...]] = set()
                remapped_pks: set[tuple[Any, ...]] = set()
                source_rows = 0
                inserted = 0
                async with src.connect() as sconn:
                    stream = await sconn.stream(sa.select(*(src_t.c[c] for c in cols)))
                    async for chunk in stream.mappings().partitions(_BATCH):
                        fresh: list[dict[str, Any]] = []
                        for raw in chunk:
                            row = dict(raw)
                            source_rows += 1
                            for col, ref in ref_cols:
                                row[col] = remap.get((ref, row[col]), row[col])
                            key = tuple(row[k] for k in pk)
                            src_pks.add(key)
                            if key in existing:
                                continue
                            if natural:
                                nk = tuple(row[k] for k in natural)
                                if nk in by_natural:
                                    remap[(name, key[0])] = by_natural[nk]
                                    remapped_pks.add(key)
                                    continue
                                by_natural[nk] = key[0]
                            if name == "reporting_names":
                                holder = name_owner.get(row["reporting_name"])
                                if holder is not None and holder != row["canonical_key"]:
                                    raise ValueError(
                                        f"reporting name {row['reporting_name']!r} is held by "
                                        f"{holder!r} in the destination but by "
                                        f"{row['canonical_key']!r} in the source; reconcile "
                                        "the batch names before ingesting"
                                    )
                                name_owner[row["reporting_name"]] = row["canonical_key"]
                            fresh.append(row)
                            existing.add(key)
                        if fresh:
                            await dconn.execute(table.insert(), fresh)
                            inserted += len(fresh)

                missing = src_pks - existing - remapped_pks
                if missing:
                    raise RuntimeError(f"{name}: {len(missing)} source rows absent after copy")
                if name == "games":
                    copied_games = {key[0] for key in src_pks}
                matched = len(src_pks & existing) + len(remapped_pks)
                counts.append(TableCount(name, source_rows, inserted, matched))

            if copied_games:
                await _apply_validity(
                    dconn, dst_md, sorted(copied_games, key=str), invalid_reason, revalidate
                )

        await _backfill_reporting_names(dst, dst_md)
        return counts
    finally:
        await src.dispose()
        await dst.dispose()


_TERMINAL_EVENT = "GameTerminated"


def _invalid_reason(
    status: str, failure_kind: str | None, has_terminal: bool, batch_reason: str | None
) -> str | None:
    """Return why a game is not valid for stats, or None when it is valid.

    Order: non-COMPLETED status (its failure reason, else ``status:<status>``), then
    a missing GameTerminated event, then the batch's ``invalid_reason``.
    """
    if status != GAME_STATUS_COMPLETED:
        return failure_kind or f"status:{status.lower()}"
    if not has_terminal:
        return "no_terminal_event"
    return batch_reason


async def _apply_validity(
    dconn: AsyncConnection,
    md: sa.MetaData,
    ids: list[Any],
    batch_reason: str | None,
    revalidate: bool = False,
) -> None:
    """Set ``valid_for_stats`` and ``valid_for_stats_reason`` on the copied games.

    Monotonic: a game already invalid is never flipped back to valid (a re-run without
    ``--invalid-reason``, or manual curation, must not re-admit an excluded batch)
    unless ``revalidate`` is set.
    """
    games_t = md.tables["games"]
    events_t = md.tables["game_events"]
    for start in range(0, len(ids), _BATCH):
        chunk = ids[start : start + _BATCH]
        games = (
            await dconn.execute(
                sa.select(
                    games_t.c.id,
                    games_t.c.status,
                    games_t.c.last_error_kind,
                    games_t.c.valid_for_stats,
                ).where(games_t.c.id.in_(chunk))
            )
        ).all()
        terminated = set(
            (
                await dconn.execute(
                    sa.select(events_t.c.game_id)
                    .where(events_t.c.game_id.in_(chunk), events_t.c.event_type == _TERMINAL_EVENT)
                    .distinct()
                )
            ).scalars()
        )
        by_reason: dict[str | None, list[Any]] = {}
        for game_id, status, failure_kind, was_valid in games:
            reason = _invalid_reason(status, failure_kind, game_id in terminated, batch_reason)
            if reason is None and not was_valid and not revalidate:
                continue
            by_reason.setdefault(reason, []).append(game_id)
        for reason, reason_ids in by_reason.items():
            await dconn.execute(
                games_t.update()
                .where(games_t.c.id.in_(reason_ids))
                .values(valid_for_stats=reason is None, valid_for_stats_reason=reason)
            )


async def _backfill_reporting_names(dst: AsyncEngine, md: sa.MetaData) -> None:
    """Assign a reporting name to every destination model config and link it."""
    mc = md.tables["model_configs"]
    mp = md.tables["model_providers"]
    rn = md.tables["reporting_names"]
    async with dst.connect() as conn:
        pairs = (
            await conn.execute(
                sa.select(mp.c.name, mc.c.model_name, mc.c.id).join(mp, mc.c.provider_id == mp.c.id)
            )
        ).all()
    for provider, model_name, config_id in pairs:
        key = canonical_model_key(provider, model_name)
        await assign_reporting_name(dst, key)
        async with dst.begin() as conn:
            # The match_performances view joins reporting_names on this column.
            await conn.execute(
                mc.update()
                .where(mc.c.id == config_id, mc.c.canonical_key.is_(None))
                .values(canonical_key=key)
            )
            await conn.execute(
                rn.update()
                .where(rn.c.canonical_key == key, rn.c.model_config_id.is_(None))
                .values(model_config_id=config_id)
            )
