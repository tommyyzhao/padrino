"""Showcase runs mini7_v2 end to end: v2 prompts, random names, flips, memory, call facts."""

from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import litellm
import pytest
from sqlalchemy import select
from typer.testing import CliRunner

from padrino import showcase
from padrino.cli import app
from padrino.db.base import create_engine, create_session_factory
from padrino.db.game_status import GAME_STATUS_COMPLETED
from padrino.db.models import AgentBuild, Game, GameEvent, GameSeat, LlmCall, PromptVersion
from padrino.llm.mock import DeterministicMockAdapter
from padrino.seat_naming import random_seat_names
from padrino.showcase import (
    PREFLIGHT_PROMPT,
    ShowcaseError,
    build_batch_plan,
    load_batch_game,
    run_showcase,
)
from tests.v2_helpers import town_win_actions, v2_script

# The pilot lineup: seven distinct models through one gateway.
ROSTER = [
    "cc/claude-sonnet-5-5",
    "cc/claude-haiku-5-5",
    "cx/gpt-6-luna",
    "gcli/grok-4.7",
    "minimax/MiniMax-M3.1-Flash",
    "muse/muse-ember-1.0",
    "clinepass/cline-pass/deepseek-v4.1-flash",
]
SEED = "v2-town-win"
IDS = [f"P{i + 1:02d}" for i in range(7)]


def test_showcase_has_no_ruleset_hard_codes() -> None:
    source = Path(showcase.__file__).read_text(encoding="utf-8")
    assert source.count("mini7_v1") == 1  # only DEFAULT_RULESET_ID
    assert "mini7_v2" not in source


def test_plan_carries_its_ruleset_and_load_returns_it(tmp_path: Path) -> None:
    plan = build_batch_plan(ROSTER, games=2, ruleset_id="mini7_v2", seed_prefix="pilot")
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan))
    seats, seed, ruleset_id = load_batch_game(path, 1)
    assert (seats, seed, ruleset_id) == (plan["games"][1]["seats"], "pilot-g02", "mini7_v2")


def test_plan_with_an_unknown_ruleset_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "plan.json"
    path.write_text(json.dumps({"ruleset_id": "nope", "games": [{"seed": "s", "seats": ROSTER}]}))
    with pytest.raises(ShowcaseError, match="unknown showcase ruleset"):
        load_batch_game(path, 0)


def test_cli_takes_the_ruleset_from_the_plan_and_rejects_a_contradiction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan = build_batch_plan(ROSTER, games=1, ruleset_id="mini7_v2", seed_prefix="pilot")
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan))
    got: dict[str, Any] = {}

    async def fake(*args: Any, **kwargs: Any) -> None:
        got.update(kwargs)

    monkeypatch.setattr("padrino.showcase.run_showcase", fake)
    ok = CliRunner().invoke(app, ["showcase", "--plan", str(path), "--game-index", "0"])
    assert ok.exit_code == 0 and got["ruleset_id"] == "mini7_v2" and got["seed"] == "pilot-g01"
    bad = CliRunner().invoke(
        app, ["showcase", "--plan", str(path), "--game-index", "0", "--ruleset", "mini7_v1"]
    )
    assert bad.exit_code == 1 and "contradicts" in bad.output


async def test_v2_showcase_runs_end_to_end_with_v2_prompts_names_flips_memory_and_call_facts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PADRINO_GATEWAY_API_KEY", "test-key-never-persist")
    roster, actions = town_win_actions(SEED)
    assert roster.all == IDS
    script = DeterministicMockAdapter(v2_script(IDS, actions))._script
    names = random_seat_names(SEED, IDS)
    id_of = {name: seat_id for seat_id, name in names.items()}
    systems: set[str] = set()
    memory_seen: list[tuple[str, str]] = []  # (previous update, memory shown)
    last_update: dict[str, str] = {}
    sent: list[dict[str, Any]] = []

    async def completion(**kwargs: Any) -> Any:
        if kwargs["messages"][1]["content"] == PREFLIGHT_PROMPT:
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=""))])
        sent.append(kwargs)
        systems.add(kwargs["messages"][0]["content"])
        observation = json.loads(kwargs["messages"][1]["content"])
        seat_id = id_of[observation["you"]["player_id"]]
        shown = observation["your_private_memory"]
        if seat_id in last_update:
            memory_seen.append((last_update[seat_id], shown))
        else:
            assert shown == ""
        response = script[(observation["phase"], seat_id)].model_copy(
            update={"memory_update": f"{observation['phase']}:{seat_id}"}
        )
        last_update[seat_id] = response.memory_update
        return SimpleNamespace(
            id="resp-1",
            model="served-" + kwargs["model"].rsplit("/", 1)[-1],
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content=response.model_dump_json()),
                    finish_reason="stop",
                )
            ],
            usage=SimpleNamespace(
                prompt_tokens=100,
                completion_tokens=50,
                completion_tokens_details=SimpleNamespace(reasoning_tokens=30),
                prompt_tokens_details=SimpleNamespace(cached_tokens=40),
            ),
            _hidden_params={"response_cost": 0.01},
        )

    monkeypatch.setattr(litellm, "acompletion", completion)
    db_url = f"sqlite+aiosqlite:///{tmp_path / 'v2.db'}"
    summary = await run_showcase(ROSTER, db_url=db_url, seed=SEED, ruleset_id="mini7_v2")
    assert summary["winner"] == "TOWN"

    # v2 prompts reached the wire, never the v1 ones.
    assert systems and all("DAY_n_NOMINATION" in s and "DAY_n_VOTE" not in s for s in systems)
    # Memory is carried forward verbatim to the same seat's next call.
    assert memory_seen and all(prev == shown for prev, shown in memory_seen)

    engine = create_engine(db_url)
    try:
        async with create_session_factory(engine)() as session:
            game = (await session.execute(select(Game))).scalar_one()
            assert (game.ruleset_id, game.status) == ("mini7_v2", GAME_STATUS_COMPLETED)
            builds = (await session.execute(select(AgentBuild))).scalars().all()
            prompt_ids = {b.prompt_version_id for b in builds}
            prompts = (
                (
                    await session.execute(
                        select(PromptVersion).where(PromptVersion.id.in_(prompt_ids))
                    )
                )
                .scalars()
                .all()
            )
            assert {p.ruleset_id for p in prompts} == {"mini7_v2"}

            events = (
                (await session.execute(select(GameEvent).order_by(GameEvent.sequence)))
                .scalars()
                .all()
            )
            roles = next(e for e in events if e.event_type == "RolesAssigned")
            assert roles.payload["seat_names"] == names  # seeded human names, not model names
            assert all(n not in " ".join(names.values()) for n in ("Claude", "Grok", "GPT"))
            deaths = [e for e in events if e.event_type == "PlayerEliminated"]
            assert deaths and all(
                d.payload["role_revealed"] is True and d.payload["role"] and d.payload["faction"]
                for d in deaths
            )
            assert {"NominationSubmitted", "TrialVoteSubmitted", "TrialResolved"} <= {
                e.event_type for e in events
            }

            calls = (await session.execute(select(LlmCall))).scalars().all()
            assert len(calls) == len(sent) and calls
            for call in calls:
                assert call.openrouter_requested_model_slug is not None
                assert (
                    call.served_model
                    == "served-" + call.openrouter_requested_model_slug.rsplit("/", 1)[-1]
                )
                assert (call.reasoning_tokens, call.cached_tokens) == (30, 40)
                assert call.finish_reason == "stop"
                assert call.attempt_index == 1
                assert call.request_sha256 and re.fullmatch(r"[0-9a-f]{64}", call.request_sha256)
            seats = (await session.execute(select(GameSeat))).scalars().all()
            assert len(seats) == 7
            assert all(s.served_model and s.served_model.startswith("served-") for s in seats)
            assert all(s.reasoning_effort is None for s in seats)  # none was sent
    finally:
        await engine.dispose()
