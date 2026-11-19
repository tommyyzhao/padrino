"""v2 prompts say an illegal action is rejected (not repaired); the tick must do exactly that."""

from __future__ import annotations

import pytest

from padrino.core.agents.contract import AgentResponse
from padrino.core.engine.actions import Action
from padrino.core.engine.event_log import EventLog
from padrino.core.engine.state import GameState, Phase, Seat
from padrino.core.enums import ActionType, Faction, PhaseKind, Role
from padrino.core.rulesets import mini7_v2
from padrino.llm.adapter import AdapterResult
from padrino.runner.tick import run_tick

SEATS = tuple(
    Seat(
        public_player_id=f"P0{i + 1}",
        seat_index=i,
        role=Role.VILLAGER if i > 1 else Role.MAFIA_GOON,
        faction=Faction.TOWN if i > 1 else Faction.MAFIA,
        alive=True,
    )
    for i in range(7)
)


def _state(kind: PhaseKind, accused: str | None = None) -> GameState:
    phase = Phase(kind=kind, day=1, round=0)
    return GameState(
        ruleset_id="mini7_v2",
        game_id="G",
        game_seed="s",
        current_phase=phase,
        seats=SEATS,
        day=1,
        accused=accused,
    )


class _Fixed:
    def __init__(self, action: Action) -> None:
        self._action = action

    async def complete(self, observation: object) -> AdapterResult:
        response = AgentResponse(
            public_message=None,
            private_message=None,
            action=self._action,
            memory_update="",
            rationale_summary=None,
        )
        return AdapterResult(
            raw_response=response.model_dump_json(), parsed_response=response, latency_ms=0
        )


@pytest.mark.parametrize("verdict", [ActionType.GUILTY, ActionType.INNOCENT, ActionType.ABSTAIN])
async def test_trial_verdict_with_a_target_is_rejected_and_recorded_as_abstain(
    verdict: ActionType,
) -> None:
    log = EventLog()
    out = await run_tick(
        _state(PhaseKind.DAY_TRIAL_VOTE, accused="P03"),
        log,
        [SEATS[4]],
        _Fixed(Action(type=verdict, target="P03")),
        timeout_s=1.0,
        ruleset=mini7_v2,
    )
    assert out["P05"].action == Action(type=ActionType.ABSTAIN, target=None)
    body = log.events[0].body
    assert body["event_type"] == "OutputInvalid"
    assert body["payload"]["reason"] == "ILLEGAL_ACTION"
    assert "must not include a target" in body["payload"]["validation_errors"][0]


async def test_self_nomination_is_rejected_and_recorded_as_noop() -> None:
    log = EventLog()
    out = await run_tick(
        _state(PhaseKind.DAY_NOMINATION),
        log,
        [SEATS[4]],
        _Fixed(Action(type=ActionType.NOMINATE, target="P05")),
        timeout_s=1.0,
        ruleset=mini7_v2,
    )
    assert out["P05"].action == Action(type=ActionType.NOOP, target=None)
    assert log.events[0].body["payload"]["reason"] == "ILLEGAL_ACTION"


async def test_clean_verdict_is_accepted_untouched() -> None:
    log = EventLog()
    out = await run_tick(
        _state(PhaseKind.DAY_TRIAL_VOTE, accused="P03"),
        log,
        [SEATS[4]],
        _Fixed(Action(type=ActionType.GUILTY, target=None)),
        timeout_s=1.0,
        ruleset=mini7_v2,
    )
    assert out["P05"].action == Action(type=ActionType.GUILTY, target=None)
    assert not log.events
