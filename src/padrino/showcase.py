"""Unranked, anonymous localhost AI games through a local OpenAI-compatible gateway."""

from __future__ import annotations

import asyncio
import itertools
import json
import re
import subprocess
import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypedDict
from urllib.parse import urlsplit

import litellm
from sqlalchemy import event, func, select
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.ext.asyncio import AsyncSession

from padrino.bootstrap import _run_migrations
from padrino.core.engine.role_assignment import Ruleset, assign_roles
from padrino.core.enums import IdentityMode, Role
from padrino.core.rulesets import get_ruleset
from padrino.db.base import create_engine, create_session_factory
from padrino.db.game_status import GAME_STATUS_RUNNING
from padrino.db.models import AgentBuild, LlmCall, ModelConfig, ModelProvider, PromptVersion
from padrino.db.repositories import games as games_repo
from padrino.economics.human_cost_governance import PRICE_BASIS_DEFAULT_ESTIMATE
from padrino.failure_attribution import attribute_failure
from padrino.gauntlets.heterogeneous import build_heterogeneous_adapter
from padrino.gauntlets.tournament import project_agent_build
from padrino.llm.adapter import AgentBuild as RuntimeBuild
from padrino.llm.adapter import LlmAdapter, ProviderNoContestError
from padrino.llm.litellm_adapter import _failure_reason
from padrino.llm.prompts import (
    CANONICAL_RESPONSE_SCHEMA,
    canonical_prompts_by_role,
    iter_canonical_prompts,
)
from padrino.llm.retry import DEFAULT_RETRY_ON
from padrino.llm.secrets import SecretResolutionError, resolve_secret
from padrino.model_names import canonical_model_key, pretty_model_name
from padrino.public.broadcast_index import mark_hidden, mark_live, mark_recent
from padrino.runner.game_runner import GameConfig, GamePersistence, run_game
from padrino.seat_naming import casual_seat_names
from padrino.settings import Settings

DEFAULT_DB_URL = "sqlite+aiosqlite:///./padrino-showcase.db"
DEFAULT_BASE_URL = "http://127.0.0.1:4000/v1"
DEFAULT_KEY_REF = "env:PADRINO_GATEWAY_API_KEY"
ADAPTER_VERSION = "showcase-v5"
DEFAULT_RULESET_ID = "mini7_v1"
DEFAULT_LANGUAGE = "English"
# Reasoning models spend output tokens thinking; 4096 left MiniMax-M3 with no answer.
DEFAULT_MAX_TOKENS = 16384
# Some gateways (e.g. 9router token-saver) inject style prompts that can flip reply language.
GATEWAY_HEADERS = {"x-9router-token-saver": "off"}
PREFLIGHT_PROMPT = "Preflight check: reply with the single word OK."
PREFLIGHT_ATTEMPTS = 3
PREFLIGHT_BACKOFF_S = 5.0
AdapterFactory = Callable[[Mapping[str, RuntimeBuild]], LlmAdapter]
Preflight = Callable[[str], Awaitable[None]]


class ShowcaseError(RuntimeError):
    """Safe operator-facing failure; never contains provider exception text.

    ``failure_class`` is the attribution of a failed game (``model`` / ``infrastructure`` /
    ``unknown``); None when no game was created.
    """

    def __init__(self, message: str, failure_class: str | None = None) -> None:
        super().__init__(message)
        self.failure_class = failure_class


class ShowcaseSummary(TypedDict):
    game_id: str
    winner: str | None
    calls: int
    # Provider-reported or listed-price cost only; never includes an estimate.
    cost_reported: float | None
    # Catch-all default-price ESTIMATE for models with no listed price and no provider cost.
    cost_estimated: float | None
    # Calls whose cost is the default estimate. No combined total is offered on purpose.
    estimated_calls: int


def _validate(
    models: Sequence[str],
    db_url: str,
    base_url: str,
    key_ref: str,
    *,
    casual: bool = False,
    ruleset_id: str = DEFAULT_RULESET_ID,
) -> None:
    ruleset = _ruleset(ruleset_id)
    if len(models) != ruleset.PLAYER_COUNT:
        raise ShowcaseError(f"{ruleset_id} requires exactly {ruleset.PLAYER_COUNT} model slugs")
    if any(not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_./:-]+", slug) for slug in models):
        raise ShowcaseError(
            "Models must be provider/model slugs, without whitespace or credentials"
        )
    # The same model in two seats would confound model-level results; casual games allow it.
    if not casual and len(set(models)) != len(models):
        duplicates = sorted({slug for slug in models if models.count(slug) > 1})
        raise ShowcaseError(f"Duplicate models not allowed in one game: {', '.join(duplicates)}")
    # ponytail: moderation is skipped for local SQLite only; before any public
    # deployment run public.moderation.is_broadcastable before publication.
    try:
        url = make_url(db_url)
    except (ArgumentError, ValueError):
        raise ShowcaseError("--db-url must be a local SQLite async URL") from None
    if url.drivername != "sqlite+aiosqlite" or url.host is not None:
        raise ShowcaseError("--db-url must use local SQLite (sqlite+aiosqlite:///...)")
    try:
        parsed = urlsplit(base_url)
        _ = parsed.port
    except ValueError:
        raise ShowcaseError("--base-url must be a valid HTTP URL") from None
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise ShowcaseError(
            "--base-url must be an HTTP URL without credentials, query, or fragment"
        )
    if not (
        re.fullmatch(r"env:[A-Za-z_][A-Za-z0-9_]*", key_ref)
        or (key_ref.startswith("file:") and Path(key_ref[5:]).is_absolute())
    ):
        raise ShowcaseError(
            "--key-ref must be env:VARIABLE or file:/absolute/path, never a raw key"
        )


def _ruleset(ruleset_id: str) -> Ruleset:
    """The registered ruleset a showcase game runs; an unknown or promptless id fails early."""
    try:
        ruleset = get_ruleset(ruleset_id)
        canonical_prompts_by_role(ruleset_id)
    except (ValueError, LookupError):
        raise ShowcaseError(f"unknown showcase ruleset {ruleset_id!r}") from None
    return ruleset


def _language_instruction(language: str) -> str:
    return (
        f"\n\nShowcase language rule: write every public_message and private_message "
        f"in {language}, regardless of the language of other players or of this prompt."
    )


def _showcase_prompts(
    language: str | None, ruleset_id: str = DEFAULT_RULESET_ID
) -> Mapping[Role, str]:
    """Canonical prompts plus an optional showcase-only language rule (hashes untouched)."""
    prompts = canonical_prompts_by_role(ruleset_id)
    if language is None:
        return prompts
    suffix = _language_instruction(language)
    return {role: text + suffix for role, text in prompts.items()}


_PARAM_REJECTED = "param_rejected:"


def _sampling_params(ruleset_id: str = DEFAULT_RULESET_ID) -> dict[str, float | int]:
    """The inference params a showcase game sends; preflight sends the same ones."""
    ruleset = get_ruleset(ruleset_id)
    return {
        "max_tokens": DEFAULT_MAX_TOKENS,
        "temperature": ruleset.TEMPERATURE,
        "top_p": ruleset.TOP_P,
    }


async def _preflight_call(
    slug: str,
    *,
    base_url: str,
    api_key: str,
    timeout_s: float,
    ruleset_id: str = DEFAULT_RULESET_ID,
) -> None:
    """One bounded call on the same litellm/gateway route games use; any answer is success.

    Reasoning models think before output, so max_tokens matches the game build and
    empty content is not a failure; only an error or exceeding ``timeout_s`` is.
    Transient errors (overload, 5xx, rate limit) get the game's retry classes, so one
    momentary 503 does not refuse a whole game; permanent ones (404, auth) fail at once.
    """
    for attempt in range(PREFLIGHT_ATTEMPTS):
        try:
            await asyncio.wait_for(
                litellm.acompletion(
                    model="openai/" + slug,
                    messages=[
                        {"role": "system", "content": "You are a connectivity check."},
                        {"role": "user", "content": PREFLIGHT_PROMPT},
                    ],
                    **_sampling_params(ruleset_id),
                    timeout=timeout_s,
                    max_retries=0,
                    api_base=base_url,
                    api_key=api_key,
                    extra_headers=GATEWAY_HEADERS,
                ),
                timeout_s,
            )
            return
        except DEFAULT_RETRY_ON:
            if attempt == PREFLIGHT_ATTEMPTS - 1:
                raise
            await asyncio.sleep(PREFLIGHT_BACKOFF_S * 2**attempt)


def _preflight_cause(exc: BaseException) -> str:
    """Fixed token for a failed probe; a rejected sampling param is named, never provider text."""
    if isinstance(exc, TimeoutError | litellm.exceptions.Timeout):
        return "timeout"
    reason = _failure_reason(exc, sent=_sampling_params())
    return reason if reason.startswith(_PARAM_REJECTED) else "error"


async def _preflight(models: Sequence[str], call: Preflight) -> None:
    """Probe each distinct slug concurrently; name every failing slug, never the cause text."""
    slugs = list(dict.fromkeys(models))
    results = await asyncio.gather(*(call(slug) for slug in slugs), return_exceptions=True)
    failed = [
        f"{slug} ({_preflight_cause(r)})"
        for slug, r in zip(slugs, results, strict=True)
        if isinstance(r, BaseException)
    ]
    if failed:
        raise ShowcaseError(f"Preflight failed for {', '.join(failed)}; no game was created")


def _sqlite_pragmas(connection: Any, _record: Any) -> None:
    cursor = connection.cursor()
    try:
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=30000")
    finally:
        cursor.close()


async def _seed_builds(
    session: AsyncSession,
    models: Sequence[str],
    *,
    base_url: str,
    key_ref: str,
    adapter_version: str = ADAPTER_VERSION,
    canonical_keys: Mapping[str, str] | None = None,
    ruleset_id: str = DEFAULT_RULESET_ID,
) -> dict[str, uuid.UUID]:
    provider = (
        await session.execute(
            select(ModelProvider)
            .where(ModelProvider.name == "gateway")
            .order_by(ModelProvider.created_at, ModelProvider.id)
            .limit(1)
        )
    ).scalar_one_or_none()
    if provider is None:
        provider = ModelProvider(name="gateway", base_url=base_url, auth_secret_ref=key_ref)
        session.add(provider)
        await session.flush()
    else:
        provider.base_url = base_url
        provider.auth_secret_ref = key_ref
    prompt: PromptVersion | None = None
    for template in iter_canonical_prompts(ruleset_id):
        row = (
            await session.execute(
                select(PromptVersion).where(PromptVersion.prompt_hash == template.prompt_hash)
            )
        ).scalar_one_or_none()
        if row is None:
            row = PromptVersion(
                ruleset_id=template.ruleset_id,
                version=template.version,
                system_prompt=template.system_prompt,
                developer_prompt=template.role_family.value,
                response_schema=CANONICAL_RESPONSE_SCHEMA,
                prompt_hash=template.prompt_hash,
            )
            session.add(row)
            await session.flush()
        if template.role_family.value == "VANILLA_TOWN":
            prompt = row
    assert prompt is not None
    builds: dict[str, uuid.UUID] = {}
    for slug in dict.fromkeys(models):
        model = (
            await session.execute(
                select(ModelConfig)
                .where(
                    ModelConfig.provider_id == provider.id,
                    ModelConfig.model_name == slug,
                    ModelConfig.litellm_model_id == "openai/" + slug,
                )
                .order_by(ModelConfig.created_at, ModelConfig.id)
                .limit(1)
            )
        ).scalar_one_or_none()
        if model is None:
            ruleset = get_ruleset(ruleset_id)
            model = ModelConfig(
                provider_id=provider.id,
                model_name=slug,
                litellm_model_id="openai/" + slug,
                default_temperature=ruleset.TEMPERATURE,
                default_top_p=ruleset.TOP_P,
                default_max_output_tokens=DEFAULT_MAX_TOKENS,
                supports_structured_outputs=True,
            )
            session.add(model)
            await session.flush()
        if canonical_keys is not None and model.canonical_key is None:
            # The ledger view groups on this; one lab map (model_names.py).
            model.canonical_key = canonical_keys[slug]
        build = (
            await session.execute(
                select(AgentBuild)
                .where(
                    AgentBuild.model_config_id == model.id,
                    AgentBuild.prompt_version_id == prompt.id,
                    AgentBuild.adapter_version == adapter_version,
                )
                .order_by(AgentBuild.created_at, AgentBuild.id)
                .limit(1)
            )
        ).scalar_one_or_none()
        if build is None:
            # Sampling params must reach the wire; the adapter forwards inference_params as-is.
            params: dict[str, float | int] = {"max_tokens": model.default_max_output_tokens}
            if model.default_temperature is not None:
                params["temperature"] = model.default_temperature
            if model.default_top_p is not None:
                params["top_p"] = model.default_top_p
            build = AgentBuild(
                display_name=slug,
                model_config_id=model.id,
                prompt_version_id=prompt.id,
                adapter_version=adapter_version,
                inference_params=params,
                active=True,
            )
            session.add(build)
            await session.flush()
        builds[slug] = build.id
    return {f"P{index + 1:02d}": builds[slug] for index, slug in enumerate(models)}


def balanced_seating(
    models: Sequence[str], seeds: Sequence[str], ruleset: Ruleset
) -> list[dict[str, str]]:
    """Per game, map seat id to model slug so each model's role counts stay even.

    Roles come from ``assign_roles`` per seed. Games are planned in order; each takes the
    model-to-seat permutation with the lowest total (model, role) count so far; ties go to
    the first permutation in ``itertools`` order. Deterministic for the same inputs.
    """
    # ponytail: greedy over games, brute force over 7! permutations per game. Fine for
    # batches of tens of games; a Hungarian assignment is the upgrade if batches grow.
    counts: dict[tuple[str, Role], int] = {}
    plans: list[dict[str, str]] = []
    for seed in seeds:
        seats = assign_roles(seed, ruleset)
        best = min(
            itertools.permutations(models),
            key=lambda perm: sum(
                counts.get((slug, seat.role), 0) for slug, seat in zip(perm, seats, strict=True)
            ),
        )
        for slug, seat in zip(best, seats, strict=True):
            counts[(slug, seat.role)] = counts.get((slug, seat.role), 0) + 1
        plans.append({seat.public_player_id: slug for slug, seat in zip(best, seats, strict=True)})
    return plans


def build_batch_plan(
    models: Sequence[str], *, games: int, ruleset_id: str, seed_prefix: str
) -> dict[str, Any]:
    """Pure batch plan: per game, its seed and ordered seat slugs (P01..P07).

    Seeds are ``<seed_prefix>-g<NN>``. Raises ValueError for a duplicate model, a wrong
    slug count for the ruleset, or an unknown ruleset id.
    """
    ruleset = get_ruleset(ruleset_id)
    if len(models) != ruleset.PLAYER_COUNT:
        raise ValueError(f"{ruleset_id} requires exactly {ruleset.PLAYER_COUNT} model slugs")
    duplicates = sorted({slug for slug in models if models.count(slug) > 1})
    if duplicates:
        raise ValueError(f"Duplicate models not allowed in one game: {', '.join(duplicates)}")
    seeds = [f"{seed_prefix}-g{index + 1:02d}" for index in range(games)]
    plans = balanced_seating(models, seeds, ruleset)
    return {
        "ruleset_id": ruleset_id,
        "seed_prefix": seed_prefix,
        "models": list(models),
        "games": [
            {
                "index": index,
                "seed": seed,
                "seats": [plan[f"P{seat + 1:02d}"] for seat in range(ruleset.PLAYER_COUNT)],
            }
            for index, (seed, plan) in enumerate(zip(seeds, plans, strict=True))
        ],
    }


def run_metadata(base_url: str) -> dict[str, Any]:
    """Run-level metadata for the ledger: git state, gateway host, non-secret headers.

    Git state comes from ``git`` in the working directory; outside a checkout both fields
    are ``None``. The gateway host omits scheme, credentials, path, and query.
    """
    try:
        sha = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True
        ).stdout.strip()
        dirty = bool(
            subprocess.run(
                ["git", "status", "--porcelain"], capture_output=True, text=True, check=True
            ).stdout.strip()
        )
    except (OSError, subprocess.CalledProcessError):
        sha, dirty = None, None
    return {
        "git_sha": sha,
        "git_dirty": dirty,
        "gateway_base_host": urlsplit(base_url).hostname,
        "gateway_headers": dict(GATEWAY_HEADERS),
    }


def load_batch_game(plan_path: Path, game_index: int) -> tuple[list[str], str, str]:
    """Return ``(seat slugs, seed, ruleset id)`` for one game in a ``build_batch_plan`` file."""
    try:
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
        game = plan["games"][game_index]
        seats, seed = list(game["seats"]), str(game["seed"])
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        raise ShowcaseError(f"--plan has no usable game at index {game_index}") from None
    ruleset_id = plan.get("ruleset_id")
    if not isinstance(ruleset_id, str):
        raise ShowcaseError("--plan has no ruleset_id")
    _ruleset(ruleset_id)
    return seats, seed, ruleset_id


def _seat_slug(models: Sequence[str], seat: str | None) -> str | None:
    """Model slug at seat ``P0N`` (showcase seats are ``models`` in order), else None."""
    if seat is None or not re.fullmatch(r"P\d{2}", seat):
        return None
    index = int(seat[1:]) - 1
    return models[index] if 0 <= index < len(models) else None


def _canonical_keys(models: Sequence[str]) -> dict[str, str]:
    """Map each slug to its canonical model key; an unmappable slug fails before any spend."""
    try:
        return {slug: canonical_model_key("gateway", slug) for slug in models}
    except ValueError as exc:
        raise ShowcaseError(str(exc)) from None


def _casual_seat_names(models: Sequence[str]) -> dict[str, str]:
    """Seat id -> model display name; copies of one model are numbered ``#1``, ``#2``."""
    return casual_seat_names(
        [f"P{index + 1:02d}" for index in range(len(models))],
        [pretty_model_name(slug) for slug in models],
    )


async def run_showcase(
    models: Sequence[str],
    *,
    db_url: str = DEFAULT_DB_URL,
    base_url: str = DEFAULT_BASE_URL,
    seed: str | None = None,
    key_ref: str = DEFAULT_KEY_REF,
    adapter_factory: AdapterFactory | None = None,
    language: str | None = DEFAULT_LANGUAGE,
    preflight: Preflight | None = None,
    casual: bool = False,
    ruleset_id: str = DEFAULT_RULESET_ID,
) -> ShowcaseSummary:
    """Preflight models, seed idempotently, publish before inference, persist one game.

    ``language`` adds a showcase-only chat-language rule to the system prompts (None
    disables it); canonical prompt rows/hashes are untouched. ``preflight`` defaults to a
    real bounded call per slug unless ``adapter_factory`` is injected (tests).
    Default is benchmark mode: duplicate models are refused and seats carry no model identity
    (the runner auto-names v2 games; v1 keeps bare ``P0N`` ids). ``casual`` allows duplicate
    models, shows every seat its model name (copies numbered) and marks the game TRANSPARENT.
    """
    _validate(models, db_url, base_url, key_ref, casual=casual, ruleset_id=ruleset_id)
    if language is not None and not re.fullmatch(r"[A-Za-z][A-Za-z -]{0,31}", language):
        raise ShowcaseError("--language must be a plain language name such as English")
    settings = Settings()
    if preflight is None and adapter_factory is None:
        try:
            api_key = resolve_secret(key_ref)
        except SecretResolutionError:
            raise ShowcaseError("Could not resolve the --key-ref credential") from None
        timeout_s = float(settings.padrino_llm_timeout_seconds)

        async def preflight(slug: str) -> None:
            await _preflight_call(
                slug,
                base_url=base_url,
                api_key=api_key,
                timeout_s=timeout_s,
                ruleset_id=ruleset_id,
            )

    keys = _canonical_keys(models)
    if preflight is not None:
        await _preflight(models, preflight)
    adapter_version = ADAPTER_VERSION if language is None else f"{ADAPTER_VERSION}+lang={language}"
    game_seed = seed if seed is not None else uuid.uuid4().hex
    try:
        await asyncio.to_thread(_run_migrations, db_url)
    except Exception:
        raise ShowcaseError("Showcase database migration failed") from None
    engine = create_engine(db_url)
    event.listen(engine.sync_engine, "connect", _sqlite_pragmas)
    session_factory = create_session_factory(engine)
    game_id: uuid.UUID | None = None
    seat_names = _casual_seat_names(models) if casual else None
    try:
        async with session_factory() as session, session.begin():
            builds = await _seed_builds(
                session,
                models,
                base_url=base_url,
                key_ref=key_ref,
                adapter_version=adapter_version,
                canonical_keys=keys,
                ruleset_id=ruleset_id,
            )
            game = await games_repo.create(
                session, ruleset_id=ruleset_id, game_seed=game_seed, status=GAME_STATUS_RUNNING
            )
            game_id = game.id
            game.identity_mode = (
                IdentityMode.TRANSPARENT if casual else IdentityMode.ANONYMOUS
            ).value
            for field, value in run_metadata(base_url).items():
                setattr(game, field, value)
            game.started_at = datetime.now(UTC)
            game.is_broadcastable = True
            await mark_live(session, game_id)
            assignments = {
                seat: await project_agent_build(session, build_id)
                for seat, build_id in builds.items()
            }
            # The adapter sends each build's inference_params as-is, so they are what was sent.
            params_sent = {seat: dict(assignments[seat].inference_params) for seat in builds}
        watch_url = f"http://localhost:5173/watch/{game_id}"
        print(f"{watch_url}?tail=1&narrated=1", flush=True)
        adapter = (
            adapter_factory(assignments)
            if adapter_factory is not None
            else build_heterogeneous_adapter(
                assignments,
                settings=settings,
                system_prompts_by_role=_showcase_prompts(language, ruleset_id),
                extra_headers=GATEWAY_HEADERS,
            )
        )
        # ponytail: no spend cap for the local showcase; add admission here and
        # a per-call budget guard when bounded recording spend is required.
        outcome = await run_game(
            GameConfig(
                game_id=str(game_id),
                game_seed=game_seed,
                ruleset_id=ruleset_id,
                timeout_s=float(settings.padrino_llm_timeout_seconds),
                seat_names=seat_names,
            ),
            adapter,
            ranked=False,
            persistence=GamePersistence(
                session_factory=session_factory,
                game_id=game_id,
                agent_builds=builds,
                params_sent=params_sent,
                league_id=None,
                ranked=False,
                settings=settings,
                db_write_lock=asyncio.Lock(),
            ),
        )
        async with session_factory() as session, session.begin():
            await mark_recent(session, game_id)
            estimated = LlmCall.price_basis == PRICE_BASIS_DEFAULT_ESTIMATE
            calls, reported, est_cost, est_calls = (
                await session.execute(
                    select(
                        func.count(LlmCall.id),
                        func.sum(LlmCall.cost_usd).filter(
                            LlmCall.price_basis.is_distinct_from(PRICE_BASIS_DEFAULT_ESTIMATE)
                        ),
                        func.sum(LlmCall.cost_usd).filter(estimated),
                        func.count(LlmCall.id).filter(estimated),
                    ).where(LlmCall.game_id == game_id)
                )
            ).one()
        summary: ShowcaseSummary = {
            "game_id": str(game_id),
            "winner": outcome.final_state.terminal_result,
            "calls": calls,
            "cost_reported": reported,
            "cost_estimated": est_cost,
            "estimated_calls": est_calls,
        }
        print(f"{watch_url}?narrated=1", flush=True)
        print(json.dumps(summary, sort_keys=True), flush=True)
        return summary
    except Exception as exc:
        # Name the failing seat number only, never the model or provider behind an AFK seat.
        # A rejected sampling param is an operator config error: name param, seat and model.
        unresponsive = exc.seat if isinstance(exc, ProviderNoContestError) else None
        rejected = (
            exc.reason
            if isinstance(exc, ProviderNoContestError)
            and re.fullmatch(r"param_rejected:[a-z_]+", exc.reason)
            else None
        )
        if rejected is not None:
            seat_slug = _seat_slug(models, unresponsive)
            where = "" if unresponsive is None else f" by seat {unresponsive}"
            detail = f"{rejected}{where}" + (f" ({seat_slug})" if seat_slug else "")
            error_kind = "param_rejected"
        elif unresponsive is not None:
            detail, error_kind = f"seat {unresponsive} stopped responding", "seat_unresponsive"
        else:
            detail, error_kind = "Showcase execution failed", "showcase_failed"
        failure_class: str | None = None
        if game_id is not None:
            async with session_factory() as session, session.begin():
                failed_game = await games_repo.mark_failed(
                    session,
                    game_id,
                    completed_at=datetime.now(UTC),
                    last_error=detail,
                    last_error_kind=error_kind,
                )
                if failed_game is not None:
                    failed_game.is_broadcastable = False
                    await mark_hidden(session, game_id)
                    attribution = await attribute_failure(
                        session, game_id, error_kind=rejected or error_kind, seat=unresponsive
                    )
                    failed_game.failure_class = attribution.failure_class
                    failed_game.failure_seat = attribution.failure_seat
                    failed_game.failure_detail = attribution.detail
                    failure_class = attribution.failure_class
        raise ShowcaseError(
            f"{detail}; committed events retained in the local database", failure_class
        ) from None
    finally:
        await engine.dispose()
