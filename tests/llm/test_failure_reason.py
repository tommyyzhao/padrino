"""Failure reason tokens: fixed vocabulary, never provider text."""

from __future__ import annotations

from padrino.llm.litellm_adapter import _failure_reason


def test_timeout_maps_to_timeout() -> None:
    assert _failure_reason(TimeoutError("slow"), sent={"temperature": 0.7}) == "TIMEOUT"


def test_rejected_sampling_param_is_named_from_fixed_vocabulary() -> None:
    exc = ValueError("Unsupported parameter: temperature is not supported for this model")
    assert _failure_reason(exc, sent={"temperature": 0.7}) == "param_rejected:temperature"


def test_unsent_param_mention_is_not_param_rejected() -> None:
    exc = ValueError("Unsupported parameter: top_p is not supported")
    assert _failure_reason(exc, sent={"temperature": 0.7}) == "PROVIDER_ERROR"


def test_unrelated_error_mentioning_a_param_stays_provider_error() -> None:
    exc = RuntimeError("upstream overloaded while sampling temperature 0.7")
    assert _failure_reason(exc, sent={"temperature": 0.7}) == "PROVIDER_ERROR"
