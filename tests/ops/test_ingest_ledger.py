"""Multi-batch ingest, monotonic validity, and the match_performances view over ingested rows."""

from __future__ import annotations

import asyncio
import hashlib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import sqlalchemy as sa

from padrino.bootstrap import _run_migrations
from padrino.db.base import create_engine, create_session_factory
from padrino.db.game_status import GAME_STATUS_COMPLETED
from padrino.db.models import (
    AgentBuild,
    GameEvent,
    GameSeat,
    ModelConfig,
    ModelProvider,
    PromptVersion,
)
from padrino.db.repositories import games
from padrino.ops.ingest import ingest
from padrino.reporting.names import canonical_model_key
from padrino.reporting.registry import assign_reporting_name


def _event(game_id: Any, seq: int, kind: str, phase: str, payload: dict[str, Any]) -> GameEvent:
    return GameEvent(
        game_id=game_id,
        sequence=seq,
        event_type=kind,
        phase=phase,
        visibility="PUBLIC",
        payload=payload,
        prev_event_hash=hashlib.sha256(f"{seq - 1}".encode()).hexdigest(),
        event_hash=hashlib.sha256(f"{seq}".encode()).hexdigest(),
    )


async def _batch(path: Path, slugs: list[str], seed: str) -> str:
    """Batch DB like a showcase run: gateway models, seats, a reporting name per model."""
    url = f"sqlite+aiosqlite:///{path}"
    await asyncio.to_thread(_run_migrations, url)
    engine = create_engine(url)
    try:
        async with create_session_factory(engine)() as session, session.begin():
            provider = ModelProvider(
                name="gateway", base_url="http://x/v1", auth_secret_ref="env:K"
            )
            session.add(provider)
            prompt = PromptVersion(
                ruleset_id="mini7_v1",
                version="v1",
                system_prompt="s",
                developer_prompt="d",
                response_schema={},
                prompt_hash=f"hash-{path.name}",
            )
            session.add(prompt)
            await session.flush()
            game = await games.create(
                session, ruleset_id="mini7_v1", game_seed=seed, status=GAME_STATUS_COMPLETED
            )
            game.completed_at = datetime.now(UTC)
            game.terminal_result = {"winner": "TOWN"}
            for index, slug in enumerate(slugs):
                model = ModelConfig(
                    provider_id=provider.id,
                    model_name=slug,
                    default_temperature=0.5,
                    default_top_p=0.9,
                    default_max_output_tokens=100,
                    supports_structured_outputs=True,
                )
                session.add(model)
                await session.flush()
                build = AgentBuild(
                    display_name=slug,
                    model_config_id=model.id,
                    prompt_version_id=prompt.id,
                    adapter_version="t",
                    inference_params={},
                    active=True,
                )
                session.add(build)
                await session.flush()
                session.add(
                    GameSeat(
                        game_id=game.id,
                        public_player_id=f"P{index + 1:02d}",
                        seat_index=index,
                        agent_build_id=build.id,
                        role="MAFIA_GOON" if index == 0 else "VILLAGER",
                        faction="MAFIA" if index == 0 else "TOWN",
                        alive=True,
                    )
                )
            session.add(
                _event(
                    game.id,
                    1,
                    "PlayerEliminated",
                    "DAY_2_VOTE",
                    {"public_player_id": "P01", "cause": "DAY_VOTE"},
                )
            )
            session.add(_event(game.id, 2, "GameTerminated", "END", {"winner": "TOWN"}))
        for slug in slugs:
            await assign_reporting_name(engine, canonical_model_key("gateway", slug))
    finally:
        await engine.dispose()
    return url


async def _scalars(url: str, sql: str) -> list[Any]:
    engine = create_engine(url)
    try:
        async with engine.connect() as conn:
            return list((await conn.execute(sa.text(sql))).all())
    finally:
        await engine.dispose()


async def test_two_batches_ingest_then_reingest_is_idempotent(tmp_path: Path) -> None:
    # Both batches name the same model; each batch DB minted its own reporting_names row ids.
    one = await _batch(tmp_path / "b1.db", ["cc/claude-haiku-5-5", "cx/gpt-6-luna"], "s1")
    two = await _batch(tmp_path / "b2.db", ["cc/claude-haiku-5-5", "gemini/gemini-3.8-flash"], "s2")
    dst = f"sqlite+aiosqlite:///{tmp_path / 'central.db'}"

    await ingest(one, dst)
    await ingest(two, dst)
    again = [*await ingest(one, dst), *await ingest(two, dst)]

    assert all(c.inserted == 0 for c in again)
    names = await _scalars(dst, "SELECT canonical_key, reporting_name FROM reporting_names")
    assert sorted(k for k, _ in names) == [
        "anthropic/claude-haiku-5-5",
        "google/gemini-3.8-flash",
        "openai/gpt-6-luna",
    ]
    assert len({n for _, n in names}) == 3
    assert (await _scalars(dst, "SELECT count(*) FROM games"))[0][0] == 2


async def test_validity_is_monotonic_across_reruns(tmp_path: Path) -> None:
    src = await _batch(tmp_path / "b.db", ["cc/claude-haiku-5-5"], "s1")
    dst = f"sqlite+aiosqlite:///{tmp_path / 'central.db'}"
    sql = "SELECT valid_for_stats, valid_for_stats_reason FROM games"

    await ingest(src, dst, invalid_reason="batch-002 no working Doctor")
    await ingest(src, dst)  # re-run without the flag must not re-admit the batch
    valid, reason = (await _scalars(dst, sql))[0]
    assert not valid
    assert reason == "batch-002 no working Doctor"

    await ingest(src, dst, revalidate=True)
    valid, reason = (await _scalars(dst, sql))[0]
    assert valid
    assert reason is None


async def test_view_derives_survival_death_phase_and_names_every_lab(tmp_path: Path) -> None:
    slugs = [
        "gemini/gemini-3.8-flash",
        "mistral/mistral-large-3",
        "deepseek/deepseek-v4",
        "qwen/qwen-4-max",
        "openrouter/anthropic/claude-x",
        "cc/claude-haiku-5-5",
    ]
    src = await _batch(tmp_path / "b.db", slugs, "s1")
    dst = f"sqlite+aiosqlite:///{tmp_path / 'central.db'}"
    await ingest(src, dst)

    rows = await _scalars(
        dst,
        "SELECT public_player_id, model_key, reporting_name, survived, death_phase"
        " FROM match_performances ORDER BY public_player_id",
    )
    assert [r.model_key for r in rows] == [
        "google/gemini-3.8-flash",
        "mistral/mistral-large-3",
        "deepseek/deepseek-v4",
        "qwen/qwen-4-max",
        "anthropic/claude-x",
        "anthropic/claude-haiku-5-5",
    ]
    assert all(r.reporting_name for r in rows)
    assert [(r.survived, r.death_phase) for r in rows] == [(0, "DAY_2_VOTE")] + [(1, None)] * 5
