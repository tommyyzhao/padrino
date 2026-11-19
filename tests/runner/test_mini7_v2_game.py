"""mini7_v2 end to end: flip on death, nomination/defense/trial phases, names, replay."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

import pytest

from padrino.core.agents.contract import AgentResponse
from padrino.core.engine.events import EventAdapter
from padrino.core.engine.replay import replay_event_log, replay_events
from padrino.core.enums import ActionType
from padrino.core.observations import Observation, build_observation
from padrino.core.rulesets import get_ruleset, mini7_v1, mini7_v2
from padrino.core.rulesets.snapshot import canonical_rules_dict, snapshot_from_ruleset
from padrino.core.spectator_projection import project_events_for_spectator
from padrino.llm.adapter import AdapterResult
from padrino.llm.mock import DeterministicMockAdapter
from padrino.runner.game_runner import GameConfig, GameOutcome, run_game
from tests.conftest import ScriptedAction
from tests.integration.test_nar_regression_corpus import _mini7_town_win_adapter
from tests.v2_helpers import Roster, town_win_actions, v2_script

SEED = "v2-town-win"


def _config(**kw: Any) -> GameConfig:
    return GameConfig(game_id="G-V2", game_seed=SEED, ruleset_id="mini7_v2", timeout_s=1.0, **kw)


async def _run(
    actions: Mapping[tuple[str, str], ScriptedAction] | None = None, **kw: Any
) -> tuple[GameOutcome, DeterministicMockAdapter, Roster]:
    roster, default = town_win_actions(SEED)
    adapter = DeterministicMockAdapter(v2_script(roster.all, actions or default))
    outcome = await run_game(_config(**kw), adapter, ranked=False)
    return outcome, adapter, roster


def _events(outcome: GameOutcome, event_type: str) -> list[dict[str, Any]]:
    return [s.body for s in outcome.event_log.events if s.body["event_type"] == event_type]


def _observe(outcome: GameOutcome, seat_id: str, ruleset: Any) -> Observation:
    seat = outcome.final_state.seat_by_public_id(seat_id)
    assert seat is not None
    return build_observation(outcome.final_state, seat, outcome.event_log, ruleset)


async def test_scripted_v2_game_runs_to_terminal_and_replays_bit_for_bit() -> None:
    outcome, _, _ = await _run()
    assert outcome.final_state.terminal_result == "TOWN"
    assert outcome.final_state.terminal_reason == "ALL_MAFIA_ELIMINATED"
    assert outcome.final_state.accused is None

    typed = tuple(EventAdapter.validate_python(s.body) for s in outcome.event_log.events)
    assert replay_events(typed) == outcome.final_state
    assert replay_event_log(outcome.event_log.events).events == outcome.event_log.events

    second, _, _ = await _run()
    assert [s.event_hash for s in second.event_log.events] == [
        s.event_hash for s in outcome.event_log.events
    ]


async def test_v2_flip_is_visible_after_day_and_night_death_and_v1_strips_it() -> None:
    outcome, _, roster = await _run()
    deaths = {
        e["payload"]["public_player_id"]: e["payload"] for e in _events(outcome, "PlayerEliminated")
    }
    day_dead, night_dead = roster.mafia[0], roster.villagers[0]
    assert deaths[day_dead]["cause"] == "day_vote"
    assert deaths[night_dead]["cause"] == "night_kill"

    survivor = roster.detective
    obs = _observe(outcome, survivor, mini7_v2)
    by_id = {d.player_id: d for d in obs.dead_players}
    assert by_id[day_dead].role is not None and by_id[day_dead].faction is not None
    assert by_id[night_dead].role is not None and by_id[night_dead].faction is not None
    elim = [e for e in obs.public_events if e.event_type == "PlayerEliminated"]
    assert elim and all("role" in e.payload and "faction" in e.payload for e in elim)

    # The very same log observed under the v1 ruleset keeps stripping (v1 path unchanged).
    v1_obs = _observe(outcome, survivor, mini7_v1)
    assert all(d.role is None and d.faction is None for d in v1_obs.dead_players)
    assert all(
        "role" not in e.payload and "faction" not in e.payload
        for e in v1_obs.public_events
        if e.event_type == "PlayerEliminated"
    )
    assert "role" not in json.loads(v1_obs.model_dump_json())["dead_players"][0]


async def test_v1_game_never_flips_in_any_prompt() -> None:
    seen: list[str] = []

    class Spy:
        inner = _mini7_town_win_adapter()

        async def complete(self, observation: Observation) -> AdapterResult:
            seen.append(observation.model_dump_json())
            return await self.inner.complete(observation)

    await run_game(
        GameConfig(game_id="G-NAR-MINI7-TOWN", game_seed="nar-corpus-mini7-town", timeout_s=1.0),
        Spy(),
        ranked=False,
    )
    assert any("PlayerEliminated" in s for s in seen)
    for dumped in seen:
        for entry in json.loads(dumped)["dead_players"]:
            assert set(entry) == {"player_id", "day_or_night", "cause"}
        for ev in json.loads(dumped)["public_events"]:
            if ev["event_type"] == "PlayerEliminated":
                assert not {"role", "faction", "role_revealed"} & set(ev["payload"])


async def test_spectator_projection_keeps_flip_only_when_role_revealed() -> None:
    outcome, _, _ = await _run()
    bodies = [dict(s.body) for s in outcome.event_log.events]
    projected = project_events_for_spectator(bodies)
    elim = [e for e in projected if e["event_type"] == "PlayerEliminated"]
    assert elim and all("role" in e["payload"] and "faction" in e["payload"] for e in elim)
    # A legacy elimination (no role_revealed marker) is still stripped.
    legacy = {
        "event_type": "PlayerEliminated",
        "visibility": "PUBLIC",
        "payload": {"public_player_id": "P01", "cause": "day_vote", "role": "MAFIA_GOON"},
    }
    assert "role" not in project_events_for_spectator([legacy])[0]["payload"]
    # SYSTEM events (roles, nightly resolution) are still dropped.
    assert not any(e["event_type"] in {"RolesAssigned", "NightResolved"} for e in projected)


async def test_defense_prompts_only_the_accused_and_trial_vote_excludes_them() -> None:
    outcome, adapter, _ = await _run()
    accused = _events(outcome, "NominationResolved")[0]["payload"]["accused"]
    defense_calls = [seat for phase, seat in adapter.calls if phase == "DAY_1_DEFENSE"]
    assert defense_calls == [accused]
    trial_voters = {seat for phase, seat in adapter.calls if phase == "DAY_1_TRIAL_VOTE"}
    assert accused not in trial_voters and len(trial_voters) == 6
    # Observers see who is on trial in their prompt.
    assert _events(outcome, "TrialVoteSubmitted")


async def test_no_trial_day_skips_defense_and_trial_and_nobody_dies() -> None:
    # Nobody nominates anyone: all three days' day phases end after NOMINATION.
    roster, _ = town_win_actions(SEED)
    adapter = DeterministicMockAdapter(v2_script(roster.all, {}))
    outcome = await run_game(_config(), adapter, ranked=False)
    phases = {phase for phase, _ in adapter.calls}
    assert "DAY_1_NOMINATION" in phases
    assert not any("DEFENSE" in p or "TRIAL" in p for p in phases)
    assert _events(outcome, "NominationResolved")[0]["payload"]["reason"] == "no_nominations"
    assert not _events(outcome, "TrialResolved")
    assert not _events(outcome, "PlayerEliminated")
    assert outcome.final_state.terminal_result == "DRAW"


async def test_single_nomination_is_not_enough_for_a_trial() -> None:
    roster, _ = town_win_actions(SEED)
    target = roster.mafia[0]
    nominator = next(s for s in roster.all if s != target)
    actions = {("DAY_1_NOMINATION", nominator): ScriptedAction(ActionType.NOMINATE, target)}
    adapter = DeterministicMockAdapter(v2_script(roster.all, actions))
    outcome = await run_game(_config(), adapter, ranked=False)
    assert _events(outcome, "NominationResolved")[0]["payload"]["reason"] == "below_threshold"
    assert not _events(outcome, "TrialResolved")


async def test_failed_conviction_clears_the_accused_and_nobody_dies() -> None:
    roster, actions = town_win_actions(SEED)
    accused = roster.mafia[0]
    voters = [s for s in roster.all if s != accused]
    mixed = dict(actions)
    for i, sid in enumerate(voters):  # 3 guilty + 3 abstain is not a majority of 6
        mixed[("DAY_1_TRIAL_VOTE", sid)] = ScriptedAction(
            ActionType.GUILTY if i < 3 else ActionType.ABSTAIN
        )
    adapter = DeterministicMockAdapter(v2_script(roster.all, mixed))
    outcome = await run_game(_config(), adapter, ranked=False)
    first = _events(outcome, "TrialResolved")[0]["payload"]
    assert (first["guilty"], first["abstain"], first["eliminated"]) == (3, 3, None)
    assert first["reason"] == "no_guilty_majority"
    assert not any(
        e["payload"]["public_player_id"] == accused for e in _events(outcome, "PlayerEliminated")
    )


def test_v1_rules_hash_is_unchanged_and_v2_differs() -> None:
    v1 = canonical_rules_dict(snapshot_from_ruleset(mini7_v1))
    assert not {"day_structure", "reveal_role_on_death", "nomination_threshold"} & set(v1)
    v2 = canonical_rules_dict(snapshot_from_ruleset(mini7_v2))
    assert v2["day_structure"] == "NOMINATION_TRIAL" and v2["reveal_role_on_death"] is True
    assert get_ruleset("mini7_v2") is mini7_v2


# ---- display names --------------------------------------------------------------------


NAMES = {f"P0{i}": n for i, n in enumerate(["Ann", "Bob", "Cy", "Dee", "Eli", "Flo", "Gus"], 1)}


def _mechanics(outcome: GameOutcome) -> list[tuple[str, str, dict[str, Any]]]:
    return [
        (s.body["event_type"], s.body["phase"], s.body["payload"])
        for s in outcome.event_log.events
        if s.body["event_type"] != "RolesAssigned"
    ]


def _by_name_script(roster: Roster) -> dict[tuple[str, str], AgentResponse]:
    """The town-win script, but every target is spelled as the seat's NAME."""
    _, actions = town_win_actions(SEED)
    renamed = {
        key: ScriptedAction(a.action_type, NAMES.get(a.target, a.target) if a.target else None)
        for key, a in actions.items()
    }
    return v2_script(roster.all, renamed)


async def test_names_show_in_prompts_and_targets_resolve_by_name_or_id() -> None:
    roster, by_id = town_win_actions(SEED)
    by_name = _by_name_script(roster)
    dumps: list[str] = []

    class Spy(DeterministicMockAdapter):
        async def complete(self, observation: Observation) -> AdapterResult:
            dumps.append(observation.model_dump_json())
            assert observation.you.player_id.startswith("P0")  # engine id stays internal
            return await super().complete(observation)

    named = await run_game(_config(seat_names=NAMES), Spy(by_name), ranked=False)
    plain = await run_game(
        _config(), DeterministicMockAdapter(v2_script(roster.all, by_id)), ranked=False
    )
    # Mechanics are identical whether a target was typed as a name or an id.
    assert named.final_state.terminal_result == plain.final_state.terminal_result == "TOWN"
    assert _mechanics(named) == _mechanics(plain)

    assert _events(named, "RolesAssigned")[0]["payload"]["seat_names"] == NAMES
    seat = named.final_state.seat_by_public_id("P03")
    assert seat is not None and seat.display_name == "Cy"

    vote_prompt = next(d for d in dumps if "DAY_1_NOMINATION" in json.loads(d)["phase"])
    obs = json.loads(vote_prompt)
    assert obs["you"]["player_id"] in NAMES.values()
    assert set(obs["alive_players"]) == set(NAMES.values())
    assert set(obs["legal_actions"]["legal_targets"]) <= set(NAMES.values())
    assert not any(f'"P0{i}"' in vote_prompt for i in range(1, 8))

    # A model answering with the raw seat id still resolves (id or name, same seat).
    roster2, ids_script = town_win_actions(SEED)
    mixed = await run_game(
        _config(seat_names=NAMES),
        DeterministicMockAdapter(v2_script(roster2.all, ids_script)),
        ranked=False,
    )
    assert _mechanics(mixed) == _mechanics(plain)


async def test_absent_names_leave_prompts_byte_identical_to_the_pinned_v1_digest() -> None:
    import hashlib

    from tests.runner.test_v1_prompt_bytes import EXPECTED_CALLS, EXPECTED_DIGEST

    dumps: list[str] = []

    class Spy:
        inner = _mini7_town_win_adapter()

        async def complete(self, observation: Observation) -> AdapterResult:
            dumps.append(observation.model_dump_json())
            return await self.inner.complete(observation)

    await run_game(
        GameConfig(
            game_id="G-NAR-MINI7-TOWN",
            game_seed="nar-corpus-mini7-town",
            timeout_s=1.0,
            seat_names=None,
        ),
        Spy(),
        ranked=False,
    )
    digest = hashlib.sha256("\n".join(sorted(dumps)).encode()).hexdigest()
    assert (digest, len(dumps)) == (EXPECTED_DIGEST, EXPECTED_CALLS)


async def test_names_work_on_a_v1_game_and_bad_names_fail_fast() -> None:
    adapter = _mini7_town_win_adapter()
    # v1 mock script keys are engine ids; the legal action targets are names but the script
    # answers with ids, which must still resolve.
    outcome = await run_game(
        GameConfig(
            game_id="G-NAR-MINI7-TOWN",
            game_seed="nar-corpus-mini7-town",
            timeout_s=1.0,
            seat_names=NAMES,
        ),
        adapter,
        ranked=False,
    )
    assert outcome.final_state.terminal_result == "TOWN"
    with pytest.raises(ValueError, match="seat_names"):
        await run_game(
            GameConfig(game_id="G", game_seed="s", timeout_s=1.0, seat_names={"P01": "Ann"}),
            DeterministicMockAdapter({}),
            ranked=False,
        )


# ---- auto seat names (benchmark / ranked) ---------------------------------------------

LAB_WORDS = ("claude", "gpt", "grok", "gemini", "muse", "minimax", "anthropic", "openai", "xai")


async def test_v2_game_without_names_gets_seeded_first_names_recorded_in_roles_assigned() -> None:
    from padrino.seat_naming import NAME_POOL, random_seat_names

    outcome, _, _ = await _run()
    recorded = _events(outcome, "RolesAssigned")[0]["payload"]["seat_names"]
    assert recorded == random_seat_names(SEED, [f"P0{i}" for i in range(1, 8)])
    assert len(set(recorded.values())) == 7 and set(recorded.values()) <= set(NAME_POOL)
    again, _, _ = await _run()
    assert [s.event_hash for s in again.event_log.events] == [
        s.event_hash for s in outcome.event_log.events
    ]


async def test_ranked_v2_prompts_carry_names_but_no_model_provider_or_lab_word() -> None:
    roster, actions = town_win_actions(SEED)
    dumps: list[str] = []

    class Spy(DeterministicMockAdapter):
        async def complete(self, observation: Observation) -> AdapterResult:
            dumps.append(observation.model_dump_json())
            return await super().complete(observation)

    outcome = await run_game(_config(), Spy(v2_script(roster.all, actions)), ranked=True)
    names = _events(outcome, "RolesAssigned")[0]["payload"]["seat_names"]
    assert dumps and not any(f'"P0{i}"' in "".join(dumps) for i in range(1, 8))
    assert any(n in "".join(dumps) for n in names.values())
    blob = "".join(dumps).lower()
    for word in (*LAB_WORDS, "model_name", "provider", "agent_build"):
        assert word not in blob, word


async def test_ranked_game_refuses_caller_supplied_names() -> None:
    with pytest.raises(ValueError, match="ranked"):
        await run_game(_config(seat_names=NAMES), DeterministicMockAdapter({}), ranked=True)
    with pytest.raises(ValueError, match="ranked"):  # v1 too: the rule is about ranked, not v2
        await run_game(
            GameConfig(game_id="G", game_seed="s", timeout_s=1.0, seat_names=NAMES),
            DeterministicMockAdapter({}),
            ranked=True,
        )


def test_auto_naming_is_on_for_v2_only_and_changes_no_v1_rules_hash() -> None:
    from padrino.core.rulesets import BUILTIN_RULESET_IDS

    assert mini7_v2.AUTO_SEAT_NAMES is True
    for ruleset_id in BUILTIN_RULESET_IDS:
        ruleset = get_ruleset(ruleset_id)
        assert bool(getattr(ruleset, "AUTO_SEAT_NAMES", False)) is (ruleset_id == "mini7_v2")
        body = canonical_rules_dict(snapshot_from_ruleset(ruleset))
        assert ("auto_seat_names" in body) is (ruleset_id == "mini7_v2")


async def test_opting_out_of_auto_names_leaves_a_v2_game_nameless() -> None:
    outcome, _, _ = await _run(auto_seat_names=False)
    assert "seat_names" not in _events(outcome, "RolesAssigned")[0]["payload"]
