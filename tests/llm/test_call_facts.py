"""Adapter call facts: served model, reasoning/cached tokens, finish_reason, attempt, request hash."""

from __future__ import annotations

import hashlib
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from litellm.exceptions import ServiceUnavailableError

from padrino.clock import canonical_json
from padrino.core.engine.actions import Action
from padrino.core.engine.state import Phase
from padrino.core.enums import ActionType, PhaseKind
from tests.llm.test_litellm_adapter import (
    _AUTH_SECRET_ENV,
    ACOMPLETION_PATH,
    SEATS,
    _build_adapter,
    _fake_completion,
    _observation,
    _valid_response_json,
)

_PHASE = Phase(kind=PhaseKind.DAY_VOTE, day=1, round=0)
_GOOD = _valid_response_json(Action(type=ActionType.ABSTAIN))
_TRANSPORT = {"api_key", "api_base", "timeout", "max_retries", "extra_headers"}


@pytest.fixture(autouse=True)
def _auth(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(_AUTH_SECRET_ENV, "test-key-value")


def _rich(content: str) -> SimpleNamespace:
    response = _fake_completion(content=content)
    response.model = "claude-sonnet-5-5-20261101"
    response.choices[0].finish_reason = "stop"
    response.usage.completion_tokens_details = SimpleNamespace(reasoning_tokens=21)
    response.usage.prompt_tokens_details = SimpleNamespace(cached_tokens=64)
    return response


async def test_reply_row_carries_every_call_fact() -> None:
    adapter = _build_adapter(fallback=None)
    with patch(ACOMPLETION_PATH, new=AsyncMock(return_value=_rich(_GOOD))) as mock:
        result = await adapter.complete(_observation(SEATS[4], _PHASE))
    assert result.served_model == "claude-sonnet-5-5-20261101"
    assert result.reasoning_tokens == 21
    assert result.cached_tokens == 64
    assert result.finish_reason == "stop"
    assert result.attempt_index == 1
    assert mock.await_args is not None
    sent = mock.await_args.kwargs
    body = {k: v for k, v in sent.items() if k not in _TRANSPORT}
    assert result.request_sha256 == hashlib.sha256(canonical_json(body).encode()).hexdigest()
    assert "test-key-value" not in canonical_json(body)


async def test_missing_facts_stay_none_never_invented() -> None:
    adapter = _build_adapter(fallback=None)
    with patch(ACOMPLETION_PATH, new=AsyncMock(return_value=_fake_completion(content=_GOOD))):
        result = await adapter.complete(_observation(SEATS[4], _PHASE))
    assert (result.served_model, result.reasoning_tokens, result.cached_tokens) == (None,) * 3
    assert result.finish_reason is None


async def test_attempt_index_counts_retries_and_reasks_and_hash_follows_the_body() -> None:
    adapter = _build_adapter(fallback=None)
    down = ServiceUnavailableError("down", llm_provider="x", model="m")
    replies = [down, _rich("not json at all"), _rich(_GOOD)]
    with patch(ACOMPLETION_PATH, new=AsyncMock(side_effect=replies)):
        result = await adapter.complete(_observation(SEATS[4], _PHASE))
    rows = [*result.attempts, result]
    assert [row.attempt_index for row in rows] == [1, 2, 3]
    assert rows[0].status == "provider_error" and rows[0].served_model is None
    # The transient retry re-sends the same body; the re-ask appends messages, so it differs.
    assert rows[0].request_sha256 == rows[1].request_sha256 != rows[2].request_sha256
