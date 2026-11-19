"""Failed games are classified model / infrastructure / unknown and stored on the game."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text

from padrino.core.agents.coercion import coerce_response_failure
from padrino.core.observations import Observation
from padrino.db.base import create_engine
from padrino.failure_attribution import (
    FAILURE_CLASS_INFRASTRUCTURE,
    FAILURE_CLASS_MODEL,
    FAILURE_CLASS_UNKNOWN,
    CallEvidence,
    classify_failure,
)
from padrino.llm.adapter import AdapterResult, ProviderNoContestError
from padrino.llm.observation_phase import phase_from_observation
from padrino.llm.retry import LlmCallFailed
from padrino.showcase import ShowcaseError, run_showcase
from tests.test_showcase import ROSTER, SEED

OK = CallEvidence("ok")
PARSE = CallEvidence("schema_violation")
TIMEOUT = CallEvidence("provider_error", "TimeoutError")
UNAVAILABLE = CallEvidence("exhausted", "ServiceUnavailableError")


@pytest.mark.parametrize(
    ("error_kind", "calls", "illegal", "expected"),
    [
        ("param_rejected", [], 0, (FAILURE_CLASS_INFRASTRUCTURE, "param_rejected")),
        (
            "seat_unresponsive",
            [OK, TIMEOUT, TIMEOUT],
            0,
            (FAILURE_CLASS_INFRASTRUCTURE, "provider_timeout"),
        ),
        (
            "seat_unresponsive",
            [OK, UNAVAILABLE],
            0,
            (FAILURE_CLASS_INFRASTRUCTURE, "provider_unavailable"),
        ),
        (
            "seat_unresponsive",
            [OK, PARSE, PARSE],
            0,
            (FAILURE_CLASS_MODEL, "parse_failures_past_reask"),
        ),
        ("seat_unresponsive", [OK, OK], 3, (FAILURE_CLASS_MODEL, "illegal_action_loop")),
        (
            "showcase_failed",
            [OK, CallEvidence("ok", "ContentPolicyViolationError")],
            0,
            (FAILURE_CLASS_MODEL, "refusal"),
        ),
        (
            "showcase_failed",
            [OK, CallEvidence("ok", None, "content_filter")],
            0,
            (FAILURE_CLASS_MODEL, "refusal"),
        ),
        ("showcase_failed", [OK], 0, (FAILURE_CLASS_UNKNOWN, "showcase_failed")),
    ],
)
def test_classify_failure(
    error_kind: str,
    calls: list[CallEvidence],
    illegal: int,
    expected: tuple[str, str],
) -> None:
    got = classify_failure(error_kind=error_kind, seat="P03", calls=calls, illegal_run=illegal)
    assert (got.failure_class, got.detail) == expected
    assert got.failure_seat == "P03"


def test_no_failing_seat_is_unknown_never_guessed() -> None:
    got = classify_failure(error_kind="showcase_failed", seat=None, calls=[], illegal_run=0)
    assert (got.failure_class, got.failure_seat) == (FAILURE_CLASS_UNKNOWN, None)


async def _failed_game(tmp_path: Path, factory: Any) -> tuple[ShowcaseError, dict[str, Any]]:
    db = tmp_path / "f.db"
    with pytest.raises(ShowcaseError) as error:
        await run_showcase(
            ROSTER, db_url=f"sqlite+aiosqlite:///{db}", seed=SEED, adapter_factory=factory
        )
    engine = create_engine(f"sqlite+aiosqlite:///{db}")
    try:
        async with engine.connect() as conn:
            row = (
                (
                    await conn.execute(
                        text(
                            "SELECT status, failure_class, failure_seat, failure_detail,"
                            " last_error_kind FROM games"
                        )
                    )
                )
                .mappings()
                .one()
            )
            view = (
                await conn.execute(
                    text(
                        "SELECT public_player_id, failure_class, is_failure_seat"
                        " FROM match_performances ORDER BY public_player_id"
                    )
                )
            ).all()
    finally:
        await engine.dispose()
    return error.value, {**row, "view": view}


class _DownSeat:
    """Every call of one seat fails at the provider; the rest answer normally."""

    def __init__(self, seat: str, kind: str, status: str) -> None:
        self._seat, self._kind, self._status = seat, kind, status

    async def complete(self, observation: Observation) -> AdapterResult:
        phase = phase_from_observation(observation)
        if observation.you.player_id == self._seat:
            return AdapterResult(
                raw_response="",
                parsed_response=coerce_response_failure(phase, "x"),
                latency_ms=0,
                status=self._status,  # type: ignore[arg-type]
                error=self._kind,
                failure=LlmCallFailed(error_kind=self._kind, error_message="m", attempts=3),
                failure_reason="TIMEOUT" if "Timeout" in self._kind else "PROVIDER_ERROR",
            )
        response = coerce_response_failure(phase, "noop")
        return AdapterResult(
            raw_response=response.model_dump_json(), parsed_response=response, latency_ms=0
        )


async def test_slow_seat_timeout_is_infrastructure_not_a_model_loss(tmp_path: Path) -> None:
    error, row = await _failed_game(
        tmp_path, lambda _: _DownSeat("P03", "TimeoutError", "provider_error")
    )
    assert error.failure_class == FAILURE_CLASS_INFRASTRUCTURE
    assert row["status"] == "FAILED"
    assert (row["failure_class"], row["failure_seat"]) == (FAILURE_CLASS_INFRASTRUCTURE, "P03")
    assert row["failure_detail"] == "provider_timeout"
    by_seat = {seat: (cls, flag) for seat, cls, flag in row["view"]}
    assert by_seat["P03"] == (FAILURE_CLASS_INFRASTRUCTURE, 1)
    assert by_seat["P01"] == (FAILURE_CLASS_INFRASTRUCTURE, 0)


async def test_param_rejected_is_infrastructure(tmp_path: Path) -> None:
    class Rejecting:
        async def complete(self, observation: Observation) -> AdapterResult:
            raise ProviderNoContestError(reason="param_rejected:temperature", seat="P02")

    error, row = await _failed_game(tmp_path, lambda _: Rejecting())
    assert error.failure_class == FAILURE_CLASS_INFRASTRUCTURE
    assert (row["failure_class"], row["failure_detail"]) == (
        FAILURE_CLASS_INFRASTRUCTURE,
        "param_rejected",
    )


async def test_unexplained_crash_is_unknown(tmp_path: Path) -> None:
    class Crashing:
        async def complete(self, observation: Observation) -> AdapterResult:
            raise RuntimeError("boom")

    error, row = await _failed_game(tmp_path, lambda _: Crashing())
    assert error.failure_class == FAILURE_CLASS_UNKNOWN
    assert row["failure_class"] == FAILURE_CLASS_UNKNOWN and row["failure_seat"] is None
