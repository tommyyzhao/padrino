"""v1 observation (prompt) bytes are pinned: new rules/names features must not move them."""

from __future__ import annotations

import hashlib

from padrino.core.observations import Observation
from padrino.llm.adapter import AdapterResult
from padrino.runner.game_runner import GameConfig, run_game
from tests.integration.test_nar_regression_corpus import _mini7_town_win_adapter

# Computed on the pre-mini7_v2 tree (HEAD a373853) from the scripted mini7 town-win game.
EXPECTED_DIGEST = "b6f2f4f6d2a90ae9b472df8f1262ae79de52756f33b75722965a1003cbf12a5b"
EXPECTED_CALLS = 61


class _Spy:
    def __init__(self) -> None:
        self.inner = _mini7_town_win_adapter()
        self.dumps: list[str] = []

    async def complete(self, observation: Observation) -> AdapterResult:
        self.dumps.append(observation.model_dump_json())
        return await self.inner.complete(observation)


async def test_v1_scripted_game_observation_bytes_are_unchanged() -> None:
    spy = _Spy()
    await run_game(
        GameConfig(game_id="G-NAR-MINI7-TOWN", game_seed="nar-corpus-mini7-town", timeout_s=1.0),
        spy,
        ranked=False,
    )
    digest = hashlib.sha256("\n".join(sorted(spy.dumps)).encode()).hexdigest()
    assert (digest, len(spy.dumps)) == (EXPECTED_DIGEST, EXPECTED_CALLS)
