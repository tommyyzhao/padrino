"""Padrino command-line interface.

Subcommands:

- ``padrino version`` — print the installed Padrino version.
- ``padrino serve`` — launch the FastAPI app via uvicorn.
- ``padrino demo-gauntlet`` — bootstrap a SQLite-backed demo league, run a
  gauntlet, and print the resulting leaderboard JSON.
- ``padrino metrics`` — read aggregated observability metrics (game counts,
  phase durations, LLM latency percentiles, timeout / invalid-JSON rates)
  from a Padrino database and print them as JSON.
- ``padrino scheduler`` — run the async gauntlet scheduler loop until SIGTERM.
- ``padrino bootstrap`` — take a fresh database to a ready-to-serve state
  (migrations, canonical prompts, default league, optional admin key, optional
  provider registration).
- ``padrino ranked-audit`` — quarantine untrusted ranked human-rating rows.
- ``padrino campaign report`` — print campaign cost/progress/ETA/convergence.
- ``padrino export game`` — emit a signed JSON bundle for one completed game.
- ``padrino game verify-restore`` — verify a restored completed game's
  ``game_events`` hash chain against ``games.event_hash_head``.
- ``padrino smoke localhost`` — release-gate smoke that runs bootstrap, brings
  up the API + scheduler as child processes, drives a mock-adapter gauntlet
  to completion, exports + ingests one game, and asserts the documented
  shape on the public read endpoints.
"""

from __future__ import annotations

import asyncio
import json
import signal
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import typer
import uvicorn

app = typer.Typer(
    name="padrino",
    help="Padrino: deterministic LLM benchmark engine for Mafia-style social deduction.",
    no_args_is_help=True,
)


@app.callback()
def _configure_logging_callback() -> None:
    """Configure structlog from settings so PADRINO_LOG_LEVEL takes effect."""
    from padrino.logging import configure_logging
    from padrino.settings import get_settings

    configure_logging(get_settings().padrino_log_level)


@app.command()
def version() -> None:
    """Print the installed Padrino version."""
    from padrino import __version__

    typer.echo(__version__)


@app.command()
def serve(
    host: str = typer.Option("127.0.0.1", help="Interface to bind."),
    port: int = typer.Option(8000, help="TCP port to listen on."),
    reload: bool = typer.Option(False, help="Enable uvicorn auto-reload (dev only)."),
    log_level: str = typer.Option("info", help="uvicorn log level."),
    db_url: str | None = typer.Option(
        None,
        "--db-url",
        envvar="PADRINO_DB_URL",
        help="SQLAlchemy async URL. Falls back to PADRINO_DB_URL / Settings default.",
    ),
) -> None:
    """Run the Padrino FastAPI app under uvicorn."""
    from padrino.api.app import create_app
    from padrino.db.base import create_engine, create_session_factory
    from padrino.settings import get_settings

    resolved_url = db_url if db_url is not None else get_settings().padrino_db_url
    engine = create_engine(resolved_url)
    session_factory = create_session_factory(engine)
    application = create_app(session_factory=session_factory)
    uvicorn.run(application, host=host, port=port, reload=reload, log_level=log_level)


@app.command("metrics")
def metrics(
    db_url: str = typer.Option(
        "sqlite+aiosqlite:///./padrino-demo.db",
        "--db-url",
        help="SQLAlchemy async URL for the Padrino database.",
    ),
) -> None:
    """Print aggregated observability metrics as JSON."""
    from padrino.db.base import create_engine, create_session_factory
    from padrino.observability.summary import (
        compute_metrics_summary,
        metrics_summary_to_dict,
    )

    async def _run() -> dict[str, Any]:
        engine = create_engine(db_url)
        try:
            session_factory = create_session_factory(engine)
            async with session_factory() as session:
                summary = await compute_metrics_summary(session)
        finally:
            await engine.dispose()
        return metrics_summary_to_dict(summary)

    payload = asyncio.run(_run())
    typer.echo(json.dumps(payload, indent=2, sort_keys=True))


catalog_app = typer.Typer(
    help="Synchronize and inspect the immutable OpenRouter model catalog.",
    no_args_is_help=True,
)
app.add_typer(catalog_app, name="catalog")


@catalog_app.command("sync")
def catalog_sync(
    db_url: str | None = typer.Option(
        None,
        "--db-url",
        envvar="PADRINO_DB_URL",
        help="SQLAlchemy async URL. Falls back to PADRINO_DB_URL / Settings default.",
    ),
) -> None:
    """Fetch and atomically publish the newest OpenRouter Models API catalog."""
    from padrino.db.base import create_engine, create_session_factory
    from padrino.openrouter.catalog_sync import CatalogSyncState, sync_openrouter_catalog
    from padrino.settings import get_settings

    settings = get_settings()
    resolved_url = db_url if db_url is not None else settings.padrino_db_url

    async def _run() -> Any:
        engine = create_engine(resolved_url)
        try:
            return await sync_openrouter_catalog(
                session_factory=create_session_factory(engine),
                settings=settings,
            )
        finally:
            await engine.dispose()

    result = asyncio.run(_run())
    typer.echo(json.dumps(result.operator_summary().model_dump(mode="json"), sort_keys=True))
    if result.state is CatalogSyncState.UNAVAILABLE:
        raise typer.Exit(code=1)


@catalog_app.command("probe")
def catalog_probe(
    catalog_content_hash: str = typer.Option(..., "--catalog-content-hash"),
    canonical_slug: str = typer.Option(..., "--model"),
    db_url: str | None = typer.Option(
        None,
        "--db-url",
        envvar="PADRINO_DB_URL",
        help="SQLAlchemy async URL. Falls back to PADRINO_DB_URL / Settings default.",
    ),
    live: bool = typer.Option(
        False, "--live", help="Use OpenRouter instead of the deterministic fake."
    ),
    spend_cap_micros: int | None = typer.Option(
        None,
        "--spend-cap-micros",
        help="Required explicit hard cap for a live probe.",
    ),
) -> None:
    """Run a rate-limited, append-only compatibility probe for one catalog model."""
    import httpx

    from padrino.db.base import create_engine, create_session_factory
    from padrino.llm.secrets import SecretResolutionError, resolve_secret
    from padrino.openrouter.compatibility_probe import (
        CompatibilityProbeError,
        CompatibilityProbeRunner,
        DeterministicFakeProbeTransport,
        HttpxOpenRouterProbeTransport,
        OpenRouterProbeTransport,
        ProbeRunMode,
    )
    from padrino.settings import get_settings

    settings = get_settings()
    resolved_url = db_url if db_url is not None else settings.padrino_db_url

    async def _run() -> Any:
        engine = create_engine(resolved_url)
        client: httpx.AsyncClient | None = None
        try:
            mode = ProbeRunMode.LIVE if live else ProbeRunMode.FAKE
            transport: OpenRouterProbeTransport
            if mode is ProbeRunMode.LIVE:
                if settings.padrino_openrouter_inference_key_ref is None:
                    raise CompatibilityProbeError("probe_live_unavailable")
                try:
                    api_key = resolve_secret(settings.padrino_openrouter_inference_key_ref)
                except SecretResolutionError as exc:
                    raise CompatibilityProbeError("probe_live_unavailable") from exc
                client = httpx.AsyncClient(timeout=settings.padrino_openrouter_timeout_seconds)
                transport = HttpxOpenRouterProbeTransport(
                    client=client,
                    base_url=settings.padrino_openrouter_base_url,
                    api_key=api_key,
                )
            else:
                transport = DeterministicFakeProbeTransport()
            runner = CompatibilityProbeRunner(
                session_factory=create_session_factory(engine),
                transport=transport,
                now=lambda: datetime.now(UTC),
                trigger_rate_limit_per_minute=(
                    settings.padrino_openrouter_probe_trigger_rate_limit_per_minute
                ),
                operator_cost_cap_micros=settings.padrino_openrouter_probe_operator_cost_cap_micros,
            )
            return await runner.run(
                catalog_content_hash=catalog_content_hash,
                canonical_slug=canonical_slug,
                mode=mode,
                trigger_key="catalog-probe-cli",
                spend_cap_micros=spend_cap_micros,
            )
        finally:
            if client is not None:
                await client.aclose()
            await engine.dispose()

    try:
        result = asyncio.run(_run())
    except CompatibilityProbeError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(json.dumps(result.operator_summary(), sort_keys=True))


@app.command("ranked-audit")
def ranked_audit(
    db_url: str = typer.Option(
        "sqlite+aiosqlite:///./padrino.db",
        "--db-url",
        envvar="PADRINO_DB_URL",
        help="SQLAlchemy async URL for the Padrino database.",
    ),
    dry_run: bool = typer.Option(
        False,
        "--dry-run",
        help="Report rows that would be quarantined without mutating human_rating.",
    ),
) -> None:
    """Audit ranked human-rating rows and quarantine untrusted rows."""
    from padrino.db.base import create_engine, create_session_factory
    from padrino.ratings.ranked_audit import audit_ranked_human_ratings

    async def _run() -> dict[str, int | bool]:
        engine = create_engine(db_url)
        try:
            session_factory = create_session_factory(engine)
            async with session_factory() as session, session.begin():
                summary = await audit_ranked_human_ratings(session, dry_run=dry_run)
        finally:
            await engine.dispose()
        return summary.to_dict()

    typer.echo(json.dumps(asyncio.run(_run()), indent=2, sort_keys=True))


@app.command("batch-plan")
def batch_plan(
    models: str = typer.Option(..., "--models", help="Comma-separated gateway model slugs."),
    games: int = typer.Option(..., "--games", min=1, help="Number of games to plan."),
    ruleset: str = typer.Option("mini7_v1", "--ruleset", help="Ruleset id."),
    seed_prefix: str = typer.Option(..., "--seed-prefix", help="Seeds are <prefix>-gNN."),
    out: Path | None = typer.Option(None, "--out", help="Write JSON here; default stdout."),
    prereg: Path | None = typer.Option(
        None,
        "--prereg",
        help="Evidence folder: write PREREG.md, manifest.json, plan.json, pilot.env and "
        "SHA256SUMS there BEFORE any game runs (refuses to overwrite).",
    ),
    base_url: str = typer.Option(
        "http://127.0.0.1:20128/v1",
        "--base-url",
        envvar="PADRINO_GATEWAY_BASE_URL",
        help="Gateway recorded in the pre-registration (--prereg only).",
    ),
    concurrency: int = typer.Option(3, "--concurrency", min=1, help="Parallel games (--prereg)."),
    timeout_s: int = typer.Option(
        300,
        "--timeout-s",
        min=1,
        help="PADRINO_LLM_TIMEOUT_SECONDS the pilot runs under (--prereg); 300 as in batch 005.",
    ),
) -> None:
    """Plan role-balanced showcase seating for a batch as JSON, no I/O beyond --out/--prereg."""
    from padrino.showcase import build_batch_plan

    try:
        plan = build_batch_plan(
            [slug.strip() for slug in models.split(",")],
            games=games,
            ruleset_id=ruleset,
            seed_prefix=seed_prefix,
        )
    except ValueError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from None
    if prereg is not None:
        from padrino.pilot import PilotError, write_prereg

        try:
            write_prereg(
                prereg, plan, base_url=base_url, concurrency=concurrency, timeout_s=timeout_s
            )
        except PilotError as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(code=1) from None
        typer.echo(f"registered in {prereg}")
    text = json.dumps(plan, indent=2, sort_keys=True) + "\n"
    if out is not None:
        out.write_text(text, encoding="utf-8")
    elif prereg is None:
        typer.echo(text, nl=False)


@app.command("pilot-guard")
def pilot_guard(
    folder: Path = typer.Argument(..., help="Evidence folder written by batch-plan --prereg."),
) -> None:
    """Refuse (exit 1) a run whose code, timeout or frozen files differ from the registration."""
    from padrino.pilot import check_prereg

    problems = check_prereg(folder)
    for problem in problems:
        typer.echo(problem, err=True)
    if problems:
        raise typer.Exit(code=1)
    typer.echo("registration matches")


@app.command("pilot-report")
def pilot_report_cmd(
    db: str = typer.Option(..., "--db", help="Batch SQLite file or sqlite+aiosqlite URL."),
    manifest: Path = typer.Option(..., "--manifest", help="manifest.json from --prereg."),
) -> None:
    """Print PASS or FAIL per pre-registered gate, plus spend and failure attribution."""
    from padrino.pilot import format_report, pilot_report

    loaded = json.loads(manifest.read_text(encoding="utf-8"))
    report = pilot_report(db, loaded)
    typer.echo(format_report(report, loaded))
    raise typer.Exit(code=0 if report["passed"] else 2)


@app.command("showcase")
def showcase(
    models: list[str] = typer.Argument(
        None,
        metavar="[MODEL ...]",
        help="Seven gateway model slugs in seat order; duplicates need --casual. Omit with --plan.",
    ),
    plan: Path | None = typer.Option(
        None, "--plan", help="batch-plan JSON; run the game at --game-index."
    ),
    game_index: int | None = typer.Option(None, "--game-index", help="Game index in --plan."),
    db_url: str = typer.Option(
        "sqlite+aiosqlite:///./padrino-showcase.db",
        "--db-url",
        help="Local SQLite async URL; use the same DB for padrino serve.",
    ),
    base_url: str = typer.Option(
        "http://127.0.0.1:4000/v1",
        "--base-url",
        envvar="PADRINO_GATEWAY_BASE_URL",
        help="OpenAI-compatible gateway endpoint.",
    ),
    seed: str | None = typer.Option(
        None, "--seed", help="Replay seed; defaults to a fresh UUID string."
    ),
    key_ref: str = typer.Option(
        "env:PADRINO_GATEWAY_API_KEY",
        "--key-ref",
        envvar="PADRINO_GATEWAY_KEY_REF",
        help="Bearer credential reference (env:VAR or file:/path), never a raw key.",
    ),
    language: str = typer.Option(
        "English",
        "--language",
        help="Public chat language rule for showcase prompts only; 'none' disables it.",
    ),
    casual: bool = typer.Option(
        False,
        "--casual",
        help="Casual game: duplicate models allowed, seats show model names, identity transparent.",
    ),
    ruleset: str | None = typer.Option(
        None,
        "--ruleset",
        help="Ruleset id (default: the --plan's ruleset, else mini7_v1).",
    ),
) -> None:
    """Run one unranked AI showcase for localhost viewing (anonymous benchmark by default)."""
    from padrino.showcase import (
        DEFAULT_RULESET_ID,
        ShowcaseError,
        load_batch_game,
        run_showcase,
    )

    try:
        if plan is not None:
            if models or game_index is None or seed is not None:
                raise ShowcaseError("--plan needs --game-index and no MODEL or --seed arguments")
            models, seed, plan_ruleset = load_batch_game(plan, game_index)
            if ruleset is not None and ruleset != plan_ruleset:
                raise ShowcaseError(f"--ruleset {ruleset} contradicts the plan's {plan_ruleset}")
            ruleset = plan_ruleset
        elif not models:
            raise ShowcaseError("Give seven MODEL slugs, or --plan with --game-index")
        asyncio.run(
            run_showcase(
                models,
                db_url=db_url,
                base_url=base_url,
                seed=seed,
                key_ref=key_ref,
                language=None if language.lower() == "none" else language,
                casual=casual,
                ruleset_id=ruleset or DEFAULT_RULESET_ID,
            )
        )
    except ShowcaseError as exc:
        typer.echo(str(exc), err=True)
        # 75 (EX_TEMPFAIL): an infrastructure failure; the pilot driver may re-run the same seed.
        raise typer.Exit(code=75 if exc.failure_class == "infrastructure" else 1) from None


@app.command("mafia2video")
def mafia2video(
    game: str = typer.Argument(..., help="COMPLETED game UUID or game_seed."),
    db_url: str = typer.Option(
        "sqlite+aiosqlite:///./padrino-showcase.db", "--db-url", help="Game database URL."
    ),
    work_dir: Path | None = typer.Option(
        None, "--work-dir", help="Cache + artifacts directory (default ./mafia2video/<game>)."
    ),
    out: Path | None = typer.Option(None, "--out", help="Final MP4 path."),
    base_url: str = typer.Option(
        "http://127.0.0.1:4000/v1",
        "--base-url",
        envvar="PADRINO_GATEWAY_BASE_URL",
        help="OpenAI-compatible gateway for the director.",
    ),
    key_ref: str = typer.Option(
        "env:PADRINO_GATEWAY_API_KEY",
        "--key-ref",
        envvar="PADRINO_GATEWAY_KEY_REF",
        help="Gateway credential reference (env:VAR or file:/path).",
    ),
    tts_key_ref: str = typer.Option(
        "env:PADRINO_TTS_GEMINI_API_KEYS",
        "--tts-key-ref",
        help="Gemini API key(s) for voices and score, comma-separated (env:VAR or file:/path).",
    ),
    tts_model: str | None = typer.Option(
        None, "--tts-model", help="Gemini TTS model for every voice (one model per film)."
    ),
    director: str = typer.Option("cc/claude-opus-5-5", "--director", help="Director model slug."),
    checker: str = typer.Option(
        "cx/gpt-6-luna", "--checker", help="Fact-check model slug; 'none' disables."
    ),
    notes: Path | None = typer.Option(None, "--notes", help="Editor's notes for the director."),
    workers: int = typer.Option(5, "--workers", help="Parallel render browsers."),
    preview: bool = typer.Option(False, "--preview", help="Render at half resolution."),
    stop_after: str | None = typer.Option(
        None, "--stop-after", help="Stop after: script, timeline or audio."
    ),
    no_polish: bool = typer.Option(
        False, "--no-polish", help="Skip the director: deterministic plan only."
    ),
    allow_unverified: bool = typer.Option(
        False, "--allow-unverified", help="Ship clips whose listening QA could not run."
    ),
) -> None:
    """Turn a recorded game into a narrated film-noir documentary (needs the video extra)."""
    from padrino.mafia2video.pipeline import make_film

    path = asyncio.run(
        make_film(
            db_url=db_url,
            game=game,
            work_dir=work_dir or Path("mafia2video") / game,
            out=out,
            director_model=director,
            checker_model=None if checker.lower() == "none" else checker,
            base_url=base_url,
            key_ref=key_ref,
            tts_key_ref=tts_key_ref,
            tts_models=(tts_model,) if tts_model else None,
            notes=notes.read_text("utf-8") if notes else "",
            workers=workers,
            scale=0.5 if preview else 1.0,
            stop_after=stop_after,
            polish=not no_polish,
            allow_unverified=allow_unverified,
        )
    )
    typer.echo(str(path))


@app.command("demo-gauntlet")
def demo_gauntlet(
    seed: str = typer.Option("demo-seed-001", "--seed", help="Gauntlet seed."),
    real: bool = typer.Option(
        False, "--real", help="Use the real LiteLLM adapter instead of the mock."
    ),
    clones: int = typer.Option(5, "--clones", help="Number of child games to schedule."),
    db_url: str = typer.Option(
        "sqlite+aiosqlite:///./padrino-demo.db",
        "--db-url",
        help="SQLAlchemy async URL for the demo database.",
    ),
) -> None:
    """Run a self-contained demo gauntlet and print the leaderboard JSON."""
    from padrino.demo_gauntlet import run_demo_gauntlet

    response = asyncio.run(run_demo_gauntlet(seed=seed, clones=clones, db_url=db_url, real=real))
    typer.echo(json.dumps(response, indent=2, sort_keys=True))


gauntlet_app = typer.Typer(
    name="gauntlet",
    help="Run multi-game heterogeneous tournaments.",
    no_args_is_help=True,
)
app.add_typer(gauntlet_app, name="gauntlet")


campaign_app = typer.Typer(
    name="campaign",
    help="Inspect benchmark campaign state.",
    no_args_is_help=True,
)
app.add_typer(campaign_app, name="campaign")


@gauntlet_app.command("run")
def gauntlet_run(
    roster: Path = typer.Option(
        ...,
        "--roster",
        help="Roster YAML: a 'roster' mapping of public_player_id (P01..P07) -> agent_build_id.",
    ),
    league_id: str = typer.Option(..., "--league-id", help="League UUID to rate under."),
    n_games: int = typer.Option(1, "--n-games", help="Number of games to play."),
    cost_cap_usd: float = typer.Option(
        20.0,
        "--cost-cap-usd",
        help="Stop before the next game once cumulative cost exceeds this ceiling.",
    ),
    gauntlet_seed: str = typer.Option(
        "gauntlet-run-001", "--gauntlet-seed", help="Deterministic gauntlet seed."
    ),
    db_url: str = typer.Option(
        "sqlite+aiosqlite:///./padrino.db",
        "--db-url",
        envvar="PADRINO_DB_URL",
        help="SQLAlchemy async URL for the Padrino database.",
    ),
) -> None:
    """Run an N-game heterogeneous tournament from a roster YAML; print the report JSON."""
    import yaml

    from padrino.db.base import create_engine, create_session_factory
    from padrino.gauntlets.evaluation import evaluate_gauntlet
    from padrino.gauntlets.tournament import run_tournament_from_roster
    from padrino.settings import get_settings

    raw = yaml.safe_load(roster.read_text(encoding="utf-8")) or {}
    roster_section = raw.get("roster", raw) if isinstance(raw, dict) else None
    if not isinstance(roster_section, dict):
        raise typer.BadParameter(
            "roster YAML must contain a 'roster' seat -> agent_build_id mapping"
        )
    try:
        roster_by_seat = {str(seat): uuid.UUID(str(bid)) for seat, bid in roster_section.items()}
    except ValueError as exc:
        raise typer.BadParameter(f"roster agent_build_id values must be UUIDs: {exc}") from exc

    async def _run() -> dict[str, Any]:
        engine = create_engine(db_url)
        try:
            session_factory = create_session_factory(engine)
            gauntlet_id, result = await run_tournament_from_roster(
                session_factory=session_factory,
                league_id=uuid.UUID(league_id),
                gauntlet_seed=gauntlet_seed,
                roster_by_seat=roster_by_seat,
                n_games=n_games,
                settings=get_settings(),
                cost_cap_usd=cost_cap_usd,
            )
            async with session_factory() as session:
                report = await evaluate_gauntlet(gauntlet_id, session)
        finally:
            await engine.dispose()
        return {
            "gauntlet_id": str(gauntlet_id),
            "games_run": result.games_run,
            "total_cost_usd": round(result.total_cost_usd, 4),
            "cost_capped": result.cost_capped,
            "report": report.model_dump(mode="json") if report is not None else None,
        }

    typer.echo(json.dumps(asyncio.run(_run()), indent=2, sort_keys=True))


@campaign_app.command("report")
def campaign_report_cmd(
    campaign_id: str = typer.Argument(..., help="UUID of the campaign to report."),
    db_url: str = typer.Option(
        "sqlite+aiosqlite:///./padrino.db",
        "--db-url",
        envvar="PADRINO_DB_URL",
        help="SQLAlchemy async URL for the Padrino database.",
    ),
    output_format: str = typer.Option(
        "json",
        "--format",
        help="Output format: json or summary.",
    ),
) -> None:
    """Print a campaign report as JSON or a compact operator summary."""
    from padrino.db.base import create_engine, create_session_factory
    from padrino.gauntlets.campaign_report import (
        CampaignReportNotFound,
        build_campaign_report,
        render_campaign_report_summary,
    )

    try:
        cid = uuid.UUID(campaign_id)
    except ValueError as exc:
        typer.echo(f"invalid campaign_id: {exc}", err=True)
        raise typer.Exit(code=2) from exc
    normalized_format = output_format.lower()
    if normalized_format not in {"json", "summary"}:
        typer.echo("--format must be 'json' or 'summary'", err=True)
        raise typer.Exit(code=2)

    async def _run() -> str:
        engine = create_engine(db_url)
        try:
            session_factory = create_session_factory(engine)
            async with session_factory() as session:
                report = await build_campaign_report(session, cid)
        finally:
            await engine.dispose()
        if normalized_format == "summary":
            return render_campaign_report_summary(report)
        return report.model_dump_json(indent=2)

    try:
        typer.echo(asyncio.run(_run()))
    except CampaignReportNotFound as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc


@app.command("scheduler")
def scheduler(
    concurrency: int = typer.Option(
        4, "--concurrency", help="Max concurrent in-flight games across all gauntlets."
    ),
    db_url: str = typer.Option(
        "sqlite+aiosqlite:///./padrino.db",
        "--db-url",
        envvar="PADRINO_DB_URL",
        help="SQLAlchemy async URL for the Padrino database.",
    ),
) -> None:
    """Run the async gauntlet scheduler until SIGTERM / SIGINT."""
    from padrino.db.base import create_engine, create_session_factory
    from padrino.runner.scheduler import run_scheduler

    async def _run() -> None:
        engine = create_engine(db_url)
        try:
            session_factory = create_session_factory(engine)
            stop_event = asyncio.Event()
            loop = asyncio.get_running_loop()

            def _request_stop() -> None:
                stop_event.set()

            for sig in (signal.SIGINT, signal.SIGTERM):
                try:
                    loop.add_signal_handler(sig, _request_stop)
                except NotImplementedError:
                    # Windows: signal handlers on loops are not supported.
                    signal.signal(sig, lambda *_a: _request_stop())

            from padrino.scheduler.bootstrap import build_scheduled_gauntlet_tick_hook
            from padrino.settings import get_settings

            settings = get_settings()
            guard = None
            if settings.padrino_enable_continuous_matchmaking:
                from padrino.public.moderation import build_guard_from_settings

                guard = build_guard_from_settings(settings)
                if guard is None:
                    typer.echo(
                        "WARNING: continuous matchmaking is enabled but no "
                        "DEEPINFRA_API_KEY resolves — the moderation gate fails "
                        "closed and NO game will be broadcastable.",
                        err=True,
                    )
            from padrino.observability.alerts import build_alert_notifier

            notifier = build_alert_notifier(settings)
            tick_hook = build_scheduled_gauntlet_tick_hook(
                session_factory, settings=settings, guard=guard, notifier=notifier
            )

            await run_scheduler(
                session_factory,
                concurrency=concurrency,
                stop_event=stop_event,
                tick_hook=tick_hook,
            )
        finally:
            await engine.dispose()

    asyncio.run(_run())


@app.command("human-lane")
def human_lane(
    concurrency: int | None = typer.Option(
        None,
        "--concurrency",
        help=(
            "Max concurrent in-flight human games on this lane. Defaults to "
            "padrino_human_lane_max_concurrent."
        ),
    ),
    db_url: str = typer.Option(
        "sqlite+aiosqlite:///./padrino.db",
        "--db-url",
        envvar="PADRINO_DB_URL",
        help="SQLAlchemy async URL for the Padrino database.",
    ),
) -> None:
    """Run the isolated human-game worker lane until SIGTERM / SIGINT.

    This is a SEPARATE process from ``padrino scheduler``: it drains human-lane
    games (seats occupied by humans) under its own concurrency cap, so
    minutes-to-hours human games never starve the benchmark scheduler.
    """
    from padrino.db.base import create_engine, create_session_factory
    from padrino.llm.adapter import AgentBuild as LlmAgentBuild
    from padrino.llm.adapter import LlmAdapter
    from padrino.runner.human_lane import AiAdapterFactory, run_human_lane
    from padrino.settings import get_settings

    settings = get_settings()
    resolved_concurrency = (
        concurrency if concurrency is not None else settings.padrino_human_lane_max_concurrent
    )
    ai_adapter_factory: AiAdapterFactory | None = None
    if settings.padrino_human_lane_mock_ai:
        from padrino.llm.mock import NoopMockAdapter

        def _mock_ai_adapter_factory(_assignments: Mapping[str, LlmAgentBuild]) -> LlmAdapter:
            return NoopMockAdapter()

        ai_adapter_factory = _mock_ai_adapter_factory

    async def _run() -> None:
        engine = create_engine(db_url)
        try:
            session_factory = create_session_factory(engine)
            stop_event = asyncio.Event()
            loop = asyncio.get_running_loop()

            def _request_stop() -> None:
                stop_event.set()

            for sig in (signal.SIGINT, signal.SIGTERM):
                try:
                    loop.add_signal_handler(sig, _request_stop)
                except NotImplementedError:
                    # Windows: signal handlers on loops are not supported.
                    signal.signal(sig, lambda *_a: _request_stop())

            await run_human_lane(
                session_factory,
                concurrency=resolved_concurrency,
                stop_event=stop_event,
                ai_adapter_factory=ai_adapter_factory,
                settings=settings,
            )
        finally:
            await engine.dispose()

    asyncio.run(_run())


@app.command("bootstrap")
def bootstrap(
    db_url: str = typer.Option(
        "sqlite+aiosqlite:///./padrino.db",
        "--db-url",
        envvar="PADRINO_DB_URL",
        help="SQLAlchemy async URL for the Padrino database.",
    ),
    with_admin_key: bool = typer.Option(
        False,
        "--with-admin-key",
        help="Mint an admin API key and print the raw value once to stdout.",
    ),
    providers: Path | None = typer.Option(
        None,
        "--providers",
        help="Path to a YAML file declaring providers to register.",
        exists=False,
        dir_okay=False,
        file_okay=True,
        resolve_path=True,
    ),
) -> None:
    """Take a fresh database to a ready-to-serve Padrino deployment."""
    from padrino.bootstrap import bootstrap as _bootstrap

    result = asyncio.run(
        _bootstrap(
            db_url=db_url,
            with_admin_key=with_admin_key,
            providers_path=providers,
        )
    )

    payload: dict[str, Any] = {
        "succeeded": result.succeeded,
        "steps": [{"name": s.name, "status": s.status, "detail": s.detail} for s in result.steps],
    }
    if result.failed_step is not None:
        payload["failed_step"] = result.failed_step
        payload["failure_message"] = result.failure_message
    if result.admin_raw_key is not None:
        payload["admin_raw_key"] = result.admin_raw_key

    typer.echo(json.dumps(payload, indent=2, sort_keys=True))
    if not result.succeeded:
        raise typer.Exit(code=1)


export_app = typer.Typer(
    name="export",
    help="Export Padrino artifacts (signed game bundles).",
    no_args_is_help=True,
)
app.add_typer(export_app)


@export_app.command("game")
def export_game_cmd(
    game_id: str = typer.Argument(..., help="UUID of the COMPLETED game to export."),
    db_url: str = typer.Option(
        "sqlite+aiosqlite:///./padrino.db",
        "--db-url",
        help="SQLAlchemy async URL for the Padrino database.",
    ),
    out: Path | None = typer.Option(
        None,
        "--out",
        help="Write the bundle JSON to this file instead of stdout.",
        dir_okay=False,
        file_okay=True,
        resolve_path=True,
    ),
    sign: bool = typer.Option(
        False,
        "--sign",
        help=(
            "Sign the bundle with the Ed25519 seed in env "
            "PADRINO_EXPORT_PRIVATE_KEY (base64, 32 bytes)."
        ),
    ),
) -> None:
    """Emit a signed JSON game-export bundle for ``game_id``."""
    import uuid as _uuid

    from padrino.db.base import create_engine, create_session_factory
    from padrino.export.bundle import Ed25519Signer, ExportError, export_game

    try:
        gid = _uuid.UUID(game_id)
    except ValueError as exc:
        typer.echo(f"invalid game_id: {exc}", err=True)
        raise typer.Exit(code=2) from exc

    signer = Ed25519Signer.from_env("PADRINO_EXPORT_PRIVATE_KEY") if sign else None

    async def _run() -> str:
        engine = create_engine(db_url)
        try:
            session_factory = create_session_factory(engine)
            async with session_factory() as session:
                bundle = await export_game(session, gid, signer=signer)
        finally:
            await engine.dispose()
        return bundle.model_dump_json(indent=2)

    try:
        rendered = asyncio.run(_run())
    except ExportError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc

    if out is None:
        typer.echo(rendered)
    else:
        out.write_text(rendered, encoding="utf-8")
        typer.echo(str(out))


game_app = typer.Typer(
    name="game",
    help="Manage and evaluate individual games.",
    no_args_is_help=True,
)
app.add_typer(game_app, name="game")


@game_app.command("verify-restore")
def game_verify_restore(
    game_id: str = typer.Argument(..., help="UUID of the restored COMPLETED game to verify."),
    db_url: str = typer.Option(
        "sqlite+aiosqlite:///./padrino.db",
        "--db-url",
        envvar="PADRINO_DB_URL",
        help="SQLAlchemy async URL for the restored Padrino database.",
    ),
) -> None:
    """Verify one restored game's persisted hash-chain rows."""
    import uuid as _uuid

    from padrino.core.engine.replay import ReplayHashMismatchError
    from padrino.db.base import create_engine, create_session_factory
    from padrino.ops.backup_restore import (
        RestoreVerification,
        RestoreVerificationError,
        verify_restored_game_hash_chain,
    )

    try:
        gid = _uuid.UUID(game_id)
    except ValueError as exc:
        typer.echo(f"invalid game_id: {exc}", err=True)
        raise typer.Exit(code=2) from exc

    async def _run() -> RestoreVerification:
        engine = create_engine(db_url)
        try:
            session_factory = create_session_factory(engine)
            async with session_factory() as session:
                return await verify_restored_game_hash_chain(session, gid)
        finally:
            await engine.dispose()

    try:
        result = asyncio.run(_run())
    except (ReplayHashMismatchError, RestoreVerificationError) as exc:
        typer.echo(
            json.dumps(
                {"game_id": game_id, "status": "failed", "error": str(exc)},
                indent=2,
                sort_keys=True,
            ),
            err=True,
        )
        raise typer.Exit(code=1) from exc

    typer.echo(
        json.dumps(
            {
                "event_count": result.event_count,
                "final_event_type": result.final_event_type,
                "game_id": str(result.game_id),
                "status": "ok",
                "tip_hash": result.tip_hash,
            },
            indent=2,
            sort_keys=True,
        )
    )


@game_app.command("evaluate-behavioral")
def game_evaluate_behavioral(
    game_id: str = typer.Argument(..., help="UUID of the COMPLETED game to evaluate."),
    db_url: str = typer.Option(
        "sqlite+aiosqlite:///./padrino.db",
        "--db-url",
        envvar="PADRINO_DB_URL",
        help="SQLAlchemy async URL for the Padrino database.",
    ),
) -> None:
    """Run post-game LLM judge behavioral evaluation for a completed game."""
    import uuid as _uuid

    from padrino.db.base import create_engine, create_session_factory
    from padrino.ratings.evaluator import evaluate_completed_game_behavioral

    try:
        gid = _uuid.UUID(game_id)
    except ValueError as exc:
        typer.echo(f"invalid game_id: {exc}", err=True)
        raise typer.Exit(code=2) from exc

    async def _run() -> int:
        engine = create_engine(db_url)
        try:
            session_factory = create_session_factory(engine)
            async with session_factory() as session, session.begin():
                persisted = await evaluate_completed_game_behavioral(session, gid)
                return len(persisted)
        finally:
            await engine.dispose()

    try:
        count = asyncio.run(_run())
        typer.echo(
            json.dumps(
                {"game_id": game_id, "status": "success", "evaluations_persisted": count}, indent=2
            )
        )
    except Exception as exc:
        typer.echo(
            json.dumps({"game_id": game_id, "status": "failed", "error": str(exc)}, indent=2),
            err=True,
        )
        raise typer.Exit(code=1) from exc


smoke_app = typer.Typer(
    name="smoke",
    help="End-to-end smoke harnesses for release-gate validation.",
    no_args_is_help=True,
)
app.add_typer(smoke_app)


@smoke_app.command("localhost")
def smoke_localhost(
    db_url: str = typer.Option(
        "sqlite+aiosqlite:///./padrino-smoke.db",
        "--db-url",
        envvar="PADRINO_DB_URL",
        help="SQLAlchemy async URL for the smoke database.",
    ),
    port: int = typer.Option(8000, "--port", help="TCP port for the spawned API child."),
    keep_running: bool = typer.Option(
        False,
        "--keep-running",
        help="Skip teardown of the spawned children on success.",
    ),
    with_human_lane: bool = typer.Option(
        False,
        "--with-human-lane",
        help="Also spawn the human-lane worker with deterministic mock AI enabled.",
    ),
    clone_count: int = typer.Option(
        1, "--clone-count", help="Number of child games to schedule in the smoke gauntlet."
    ),
    timeout_s: float = typer.Option(
        120.0,
        "--timeout-s",
        help="Maximum seconds to wait for the gauntlet to reach COMPLETED.",
    ),
) -> None:
    """Run the localhost end-to-end smoke harness (US-068)."""
    from padrino.smoke import run_smoke_subprocess

    result = asyncio.run(
        run_smoke_subprocess(
            db_url=db_url,
            port=port,
            keep_running=keep_running,
            with_human_lane=with_human_lane,
            clone_count=clone_count,
            gauntlet_timeout_s=timeout_s,
        )
    )
    typer.echo(json.dumps(result.to_dict(), indent=2, sort_keys=True))
    if not result.succeeded:
        raise typer.Exit(code=1)


_REPORTING_DB_URL = typer.Option(
    "sqlite+aiosqlite:///./padrino.db",
    "--db-url",
    envvar="PADRINO_DB_URL",
    help="SQLAlchemy async URL for the Padrino database.",
)


@game_app.command("reap-orphans")
def game_reap_orphans(
    db_url: str = _REPORTING_DB_URL,
    apply: bool = typer.Option(
        False,
        "--apply",
        help="Mark orphans FAILED with last_error_kind=orphaned. Default is dry-run.",
    ),
    stale_minutes: int = typer.Option(
        60,
        "--stale-minutes",
        min=1,
        help="Only reap games whose last event is older than this (showcase holds no lease).",
    ),
) -> None:
    """List RUNNING games with no GameTerminated, no live lease and no recent event."""
    from datetime import UTC, datetime

    from padrino.db.base import create_engine, create_session_factory
    from padrino.db.game_status import GAME_STATUS_FAILED
    from padrino.ops.reap_orphans import reap_orphans

    async def _run() -> list[str]:
        engine = create_engine(db_url)
        try:
            factory = create_session_factory(engine)
            async with factory() as session, session.begin():
                reports = await reap_orphans(
                    session, now=datetime.now(UTC), apply=apply, stale_minutes=stale_minutes
                )
            return [f"{r.game_id}\t{r.last_event_type or '-'}" for r in reports]
        finally:
            await engine.dispose()

    lines = asyncio.run(_run())
    verb = GAME_STATUS_FAILED if apply else "would fail"
    for line in lines:
        typer.echo(f"{verb}\t{line}")
    typer.echo(f"{len(lines)} orphan(s){'' if apply else ' (dry-run; pass --apply)'}")


@app.command("ingest")
def ingest_batch(
    src: str = typer.Option(..., "--from", help="Source batch SQLAlchemy URL (read-only)."),
    dst: str = typer.Option(
        ..., "--to", help="Central ledger SQLAlchemy URL (migrated, then written)."
    ),
    invalid_reason: str | None = typer.Option(
        None,
        "--invalid-reason",
        help="Mark every copied game valid_for_stats=false with this reason.",
    ),
    revalidate: bool = typer.Option(
        False,
        "--revalidate",
        help="Allow games already marked invalid to become valid again (default: stay invalid).",
    ),
) -> None:
    """Idempotently copy one batch DB into the central ledger DB."""
    from padrino.ops.ingest import ingest

    counts = asyncio.run(ingest(src, dst, invalid_reason=invalid_reason, revalidate=revalidate))
    for c in counts:
        typer.echo(f"{c.table}\tsource={c.source_rows}\tinserted={c.inserted}\tmatched={c.matched}")


ledger_app = typer.Typer(help="Central ledger utilities.", no_args_is_help=True)
app.add_typer(ledger_app, name="ledger")


@ledger_app.command("export-d1")
def ledger_export_d1(
    src: Path = typer.Option(..., "--from", help="SQLite ledger file (read-only)."),
    out: Path = typer.Option(..., "--out", help="Empty directory to write schema and chunks."),
) -> None:
    """Write D1-importable schema.sql and INSERT OR IGNORE data chunks."""
    from padrino.ops.ledger_export import export_d1

    report = export_d1(src, out)
    for table, count in report.row_counts.items():
        typer.echo(f"{table}\trows={count}")
    typer.echo(f"chunks={len(report.data_files)} out={report.out_dir}")


if __name__ == "__main__":
    app()
