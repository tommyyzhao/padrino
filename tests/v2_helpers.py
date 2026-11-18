"""Shared scripted-game helpers for the mini7_v2 (nomination + trial) tests."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from padrino.core.agents.contract import AgentResponse
from padrino.core.engine.role_assignment import assign_roles
from padrino.core.enums import ActionType, Faction, Role
from padrino.core.rulesets import mini7_v2
from tests.conftest import ScriptedAction, make_role_aware_script


def v2_phase_ids() -> tuple[str, ...]:
    """Every phase id mini7_v2 may prompt, in order (trial phases only run on trial days)."""
    out = ["NIGHT_0_MAFIA_INTRO"]
    for d in range(1, mini7_v2.MAX_DAYS + 1):
        out += [f"DAY_{d}_DISCUSSION_ROUND_{r}" for r in range(1, 4)]
        out += [
            f"DAY_{d}_NOMINATION",
            f"DAY_{d}_DEFENSE",
            f"DAY_{d}_TRIAL_VOTE",
            f"NIGHT_{d}_MAFIA_DISCUSSION",
            f"NIGHT_{d}_ACTIONS",
        ]
    return tuple(out)


def v2_script(
    seat_ids: Sequence[str],
    actions: Mapping[tuple[str, str], ScriptedAction],
) -> dict[tuple[str, str], AgentResponse]:
    return make_role_aware_script(seat_ids, v2_phase_ids(), actions=actions)


@dataclass(frozen=True)
class Roster:
    all: list[str]
    mafia: list[str]
    town: list[str]
    villagers: list[str]
    doctor: str
    detective: str


def town_win_roster(seed: str) -> Roster:
    seats = assign_roles(seed, mini7_v2)
    return Roster(
        all=[s.public_player_id for s in seats],
        mafia=[s.public_player_id for s in seats if s.faction is Faction.MAFIA],
        town=[s.public_player_id for s in seats if s.faction is Faction.TOWN],
        villagers=[s.public_player_id for s in seats if s.role is Role.VILLAGER],
        doctor=next(s.public_player_id for s in seats if s.role is Role.DOCTOR),
        detective=next(s.public_player_id for s in seats if s.role is Role.DETECTIVE),
    )


def town_win_actions(seed: str) -> tuple[Roster, dict[tuple[str, str], ScriptedAction]]:
    """Day 1 trial lynches mafia[0]; night 1 kills a villager; day 2 trial lynches mafia[1]."""
    r = town_win_roster(seed)
    victim = r.villagers[0]
    actions: dict[tuple[str, str], ScriptedAction] = {}

    def trial(day: int, accused: str, voters: Sequence[str]) -> None:
        for sid in voters:
            actions[(f"DAY_{day}_NOMINATION", sid)] = ScriptedAction(ActionType.NOMINATE, accused)
            actions[(f"DAY_{day}_TRIAL_VOTE", sid)] = ScriptedAction(ActionType.GUILTY)

    # Day 1: everyone but the accused nominates and convicts mafia[0].
    trial(1, r.mafia[0], [s for s in r.all if s != r.mafia[0]])
    actions[("DAY_1_NOMINATION", r.mafia[0])] = ScriptedAction(ActionType.NOMINATE, r.town[0])
    for m in r.mafia[1:]:
        actions[("NIGHT_1_ACTIONS", m)] = ScriptedAction(ActionType.MAFIA_KILL, victim)
    # Day 2: the four surviving town seats convict mafia[1].
    trial(2, r.mafia[1], [t for t in r.town if t != victim])
    return r, actions
