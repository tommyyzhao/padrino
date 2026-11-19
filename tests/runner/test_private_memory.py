"""``memory_update`` is carried into the same seat's next observation (benchmark tick)."""

from __future__ import annotations

from itertools import pairwise

import pytest

from padrino.core.agents.coercion import coerce_response_failure
from padrino.core.agents.contract import ResponseError
from padrino.core.observations import Observation
from padrino.llm.adapter import AdapterResult
from padrino.llm.observation_phase import phase_from_observation
from padrino.runner.game_runner import GameConfig, run_game


class _MemoryAdapter:
    """Records the memory each seat is shown and answers with a fresh ``memory_update``."""

    def __init__(self, update_for: object = None, broken_phase: str | None = None) -> None:
        self.seen: list[tuple[str, str, str]] = []
        self._update_for = update_for
        self._broken_phase = broken_phase

    def update(self, observation: Observation) -> str:
        if callable(self._update_for):
            result = self._update_for(observation)
            assert isinstance(result, str)
            return result
        return f"note:{observation.phase}:{observation.you.player_id}"

    async def complete(self, observation: Observation) -> AdapterResult:
        self.seen.append(
            (observation.phase, observation.you.player_id, observation.your_private_memory)
        )
        if observation.phase == self._broken_phase:
            return AdapterResult(
                raw_response="oops",
                parsed_response=ResponseError(reason="INVALID_JSON"),
                latency_ms=0,
                status="invalid_json",
            )
        response = coerce_response_failure(phase_from_observation(observation), "noop")
        response = response.model_copy(update={"memory_update": self.update(observation)})
        return AdapterResult(
            raw_response=response.model_dump_json(), parsed_response=response, latency_ms=0
        )


def _config(ruleset_id: str) -> GameConfig:
    return GameConfig(game_id="G-MEM", game_seed="mem-seed", ruleset_id=ruleset_id, timeout_s=1.0)


@pytest.mark.parametrize("ruleset_id", ["mini7_v1", "mini7_v2"])
async def test_each_seat_sees_its_own_latest_memory_update(ruleset_id: str) -> None:
    adapter = _MemoryAdapter()
    await run_game(_config(ruleset_id), adapter, ranked=False)

    by_seat: dict[str, list[tuple[str, str]]] = {}
    for phase, seat, memory in adapter.seen:
        by_seat.setdefault(seat, []).append((phase, memory))
    assert len(by_seat) == 7
    for seat, calls in by_seat.items():
        assert calls[0][1] == ""
        assert len(calls) > 5
        for (previous_phase, _), (_, shown) in pairwise(calls):
            assert shown == f"note:{previous_phase}:{seat}"


async def test_empty_update_keeps_the_previous_memory() -> None:
    adapter = _MemoryAdapter(
        update_for=lambda obs: "first" if obs.phase == "NIGHT_0_MAFIA_INTRO" else ""
    )
    await run_game(_config("mini7_v1"), adapter, ranked=False)
    later = [memory for phase, _, memory in adapter.seen if phase != "NIGHT_0_MAFIA_INTRO"]
    assert later and {memory for memory in later if memory} == {"first"}


async def test_unusable_reply_does_not_wipe_memory() -> None:
    adapter = _MemoryAdapter(broken_phase="DAY_1_DISCUSSION_ROUND_2")
    await run_game(_config("mini7_v1"), adapter, ranked=False)
    seat_p01 = [(phase, memory) for phase, seat, memory in adapter.seen if seat == "P01"]
    phases = [phase for phase, _ in seat_p01]
    after = seat_p01[phases.index("DAY_1_DISCUSSION_ROUND_2") + 1]
    assert after[1] == "note:DAY_1_DISCUSSION_ROUND_1:P01"


async def test_memory_is_capped_at_the_ruleset_limit() -> None:
    adapter = _MemoryAdapter(update_for=lambda _obs: "x" * 5000)
    await run_game(_config("mini7_v1"), adapter, ranked=False)
    shown = [memory for _, _, memory in adapter.seen if memory]
    assert shown and {len(memory) for memory in shown} == {1200}


async def test_ranked_games_drop_memory_naming_forbidden_tokens() -> None:
    adapter = _MemoryAdapter(update_for=lambda _obs: "my model_id is secret")
    await run_game(_config("mini7_v1"), adapter, ranked=True)
    assert {memory for _, _, memory in adapter.seen} == {""}
