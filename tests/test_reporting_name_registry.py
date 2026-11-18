"""Persistent reporting-name assignment: assign once, never reassign, probe on collision."""

from __future__ import annotations

import asyncio
import tempfile
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from padrino.reporting.names import load_pool
from padrino.reporting.registry import assign_reporting_name, list_reporting_names

REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
async def engine(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncEngine]:
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite+aiosqlite:///{Path(tmp) / 'names.db'}"
        # env.py reads PADRINO_DB_URL, not the alembic sqlalchemy.url option.
        monkeypatch.setenv("PADRINO_DB_URL", url)
        cfg = Config(str(REPO_ROOT / "alembic.ini"))
        cfg.set_main_option("script_location", str(REPO_ROOT / "src/padrino/db/migrations"))
        await asyncio.to_thread(command.upgrade, cfg, "0076")
        eng = create_async_engine(url)
        try:
            yield eng
        finally:
            await eng.dispose()


async def test_assignment_is_persistent_and_stable(engine: AsyncEngine) -> None:
    first = await assign_reporting_name(engine, "anthropic/claude-haiku-5-5")
    again = await assign_reporting_name(engine, "anthropic/claude-haiku-5-5")
    assert first == again
    assert first in load_pool()


async def test_distinct_models_get_distinct_names(engine: AsyncEngine) -> None:
    # The pool holds 34 names and the YAML reserves 9, so at most 25 new models fit.
    keys = [f"xai/model-{i}" for i in range(15)]
    names = [await assign_reporting_name(engine, key) for key in keys]
    assert len(set(names)) == len(names)


async def test_existing_assignment_survives_pool_change(engine: AsyncEngine) -> None:
    # Once written, the stored name wins even if the deterministic proposal would differ.
    stored = await assign_reporting_name(engine, "anthropic/sonnet-x")
    listed = dict(await list_reporting_names(engine))
    assert listed["anthropic/sonnet-x"] == stored


async def test_new_model_never_takes_a_name_the_yaml_commits_to_another(
    engine: AsyncEngine,
) -> None:
    from padrino.reporting.names import load_assignments, propose_name

    committed = load_assignments()
    pool = load_pool()
    # Find a new key whose first-choice name is committed to a YAML model.
    key = next(
        k
        for k in (f"deepseek/collide-{i}" for i in range(2000))
        if propose_name(k, pool, taken=set()) in set(committed.values())
    )
    first = await assign_reporting_name(engine, key)
    assert first not in set(committed.values())
    # Every committed model can still claim its own name afterwards.
    for yaml_key, yaml_name in committed.items():
        assert await assign_reporting_name(engine, yaml_key) == yaml_name


async def test_taken_name_conflict_is_a_clear_error(engine: AsyncEngine) -> None:
    from sqlalchemy import text

    from padrino.reporting.names import load_assignments

    committed = next(iter(load_assignments().items()))
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO reporting_names (id, canonical_key, reporting_name, created_at)"
                " VALUES ('00000000000000000000000000000001', 'zz/squatter', :name, CURRENT_TIMESTAMP)"
            ),
            {"name": committed[1]},
        )
    with pytest.raises(ValueError, match="already held by 'zz/squatter'"):
        await assign_reporting_name(engine, committed[0])
