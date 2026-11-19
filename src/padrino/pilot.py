"""Pilot pre-registration, manifest, guard and report for a seeded batch.

``write_prereg`` freezes the hypotheses, gates, stop rules, lineup, seeds, git state, effective
timeouts, gateway host and price table into an evidence folder BEFORE any game runs.
``check_prereg`` is the guard the driver script runs first: it refuses a run whose code,
timeouts or frozen files differ from what was registered. ``pilot_report`` later reads the
batch DB read-only and prints PASS or FAIL per gate, with spend and failure attribution.

Impure ops module (git, filesystem, wall clock); pure-core never imports it.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import sqlite3
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from padrino.core.rulesets import get_ruleset
from padrino.llm.litellm_adapter import _BUDGET_FRACTION
from padrino.llm.retry import default_retry_policy
from padrino.pricing import call_cost_usd, freeze_price_table, price_entry
from padrino.settings import Settings

MANIFEST_VERSION = 1
PREREG_FILE = "PREREG.md"
MANIFEST_FILE = "manifest.json"
PLAN_FILE = "plan.json"
ENV_FILE = "pilot.env"
SUMS_FILE = "SHA256SUMS"
FROZEN_FILES = (PREREG_FILE, MANIFEST_FILE, PLAN_FILE, ENV_FILE)
# The outer phase deadline adds this to the adapter budget (game_runner.PERSISTENCE_SLACK_S).
_PHASE_SLACK_S = 2.0
STOP_AFTER_FAILED_ATTEMPTS = 3
_PARSE_STATUSES = ("invalid_json", "schema_violation")


class PilotError(RuntimeError):
    """Operator-facing failure; never contains credentials."""


def default_gates(planned: int) -> dict[str, Any]:
    """The user-approved "standard" gates, scaled to the planned game count (10 -> 8 / 3)."""
    return {
        "min_completed": -(-8 * planned // 10),
        "max_parse_failure_rate": 0.02,
        "max_draws": 3 * planned // 10,
        "min_trial_day_share": 0.6,
    }


def _run(*args: str) -> str | None:
    try:
        return subprocess.run(args, capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return None


def git_state() -> dict[str, Any]:
    """Git sha, dirty flag and a hash of the tracked diff (None outside a checkout)."""
    sha = (_run("git", "rev-parse", "HEAD") or "").strip() or None
    porcelain = _run("git", "status", "--porcelain")
    diff = _run("git", "diff", "HEAD")
    return {
        "git_sha": sha,
        "git_dirty": None if porcelain is None else bool(porcelain.strip()),
        "git_diff_sha256": None if diff is None else hashlib.sha256(diff.encode()).hexdigest(),
    }


def _file_sha256(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def effective_timeouts(settings: Settings, timeout_s: float | None) -> dict[str, Any]:
    """The deadlines a game really runs under (the ruleset snapshot's 45 s is not one).

    ``timeout_s`` is the value the pilot driver exports as ``PADRINO_LLM_TIMEOUT_SECONDS``;
    None records the settings default.
    """
    configured = float(timeout_s if timeout_s is not None else settings.padrino_llm_timeout_seconds)
    budget = configured * _BUDGET_FRACTION
    return {
        "llm_timeout_seconds_configured": configured,
        "adapter_budget_seconds": budget,
        "phase_deadline_seconds": max(configured, budget + _PHASE_SLACK_S),
        "reask_invalid": settings.padrino_llm_reask_invalid,
        "seat_failure_limit": settings.padrino_llm_seat_failure_limit,
        "retry_max_attempts": default_retry_policy().max_attempts,
    }


def build_manifest(
    plan: Mapping[str, Any],
    *,
    base_url: str,
    settings: Settings,
    git: Mapping[str, Any],
    today: date,
    created_at: str,
    concurrency: int,
    uv_lock_sha256: str | None,
    timeout_s: float | None = None,
) -> dict[str, Any]:
    models = list(plan["models"])
    ruleset = get_ruleset(plan["ruleset_id"])
    parts = urlsplit(base_url)
    return {
        "manifest_version": MANIFEST_VERSION,
        "created_at": created_at,
        "ruleset_id": plan["ruleset_id"],
        "seed_prefix": plan["seed_prefix"],
        "models": models,
        "plan": dict(plan),
        "git": dict(git),
        "uv_lock_sha256": uv_lock_sha256,
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "litellm": _litellm_version(),
        },
        "gateway": {"host": parts.netloc, "base_url": base_url},
        "timeouts": effective_timeouts(settings, timeout_s),
        "sampling": {
            "temperature": ruleset.TEMPERATURE,
            "top_p": ruleset.TOP_P,
            "max_tokens": _max_tokens(),
        },
        "concurrency": concurrency,
        "stop_after_failed_attempts": STOP_AFTER_FAILED_ATTEMPTS,
        "gates": default_gates(len(plan["games"])),
        "prices": freeze_price_table(models, today),
    }


def _litellm_version() -> str:
    from importlib.metadata import version

    return version("litellm")


def _max_tokens() -> int:
    from padrino.showcase import DEFAULT_MAX_TOKENS

    return DEFAULT_MAX_TOKENS


def render_prereg(m: Mapping[str, Any]) -> str:
    gates = m["gates"]
    games = m["plan"]["games"]
    n = len(games)
    t = m["timeouts"]
    prices = m["prices"]
    unpriced = [slug for slug, entry in prices["entries"].items() if entry is None]
    seats = "\n".join(
        f"| {g['index']} | `{g['seed']}` | " + ", ".join(f"`{s}`" for s in g["seats"]) + " |"
        for g in games
    )
    lines = [
        f"# PREREG: {m['ruleset_id']} pilot, {n} games",
        "",
        f"Registered {m['created_at']}. Frozen: written before any game runs; its SHA-256 is in",
        f"`{SUMS_FILE}` and `{MANIFEST_FILE}`. `padrino pilot-guard` refuses a run that differs.",
        "",
        "## Hypotheses (harness checks only)",
        "",
        f"1. `{m['ruleset_id']}` games run to completion through the gateway with this lineup.",
        "2. Models follow the JSON contract: parse failures stay rare.",
        "3. The nomination/trial day actually produces trials; it does not stall.",
        "4. Games end in a faction win, not mostly in MAX_DAYS draws.",
        "5. Informational: each seat's `memory_update` reaches its next observation.",
        "",
        f"With n={n}, a win-rate claim has a Wilson interval of about +-30 pp. No per-model and",
        "no per-faction performance claims are made from this pilot.",
        "",
        "## Gates",
        "",
        "PASS only if ALL hold. Games are the planned seeds; a retry of a seed counts once",
        "(the completed attempt, else the latest).",
        "",
        "| Gate | Rule |",
        "|---|---|",
        f"| completed | at least {gates['min_completed']} of {n} planned games COMPLETED |",
        f"| parse failures | at most {gates['max_parse_failure_rate']:.0%} of llm_calls rows "
        "(status invalid_json or schema_violation, all attempts of all games) |",
        f"| draws | at most {gates['max_draws']} of {n} games end in a DRAW |",
        f"| trial days | trial held on at least {gates['min_trial_day_share']:.0%} of days "
        "(NominationResolved with an accused / all NominationResolved, counted games) |",
        "",
        "## Stop rules",
        "",
        f"- Stop launching games once {m['stop_after_failed_attempts']} game attempts have failed.",
        "- A failed game is never silently dropped: it is reported with its attribution.",
        "",
        "## Failure attribution",
        "",
        "- Model-caused (counts against the model): refusal, parse failures past the re-ask,",
        "  an illegal-action loop.",
        "- Infrastructure (excluded): provider 5xx, timeout (a slow model timing out is",
        "  infrastructure, not a model loss), gateway error, param_rejected.",
        "- Anything else is `unknown`, never guessed. Stored on the game as `failure_class`,",
        "  `failure_seat`, `failure_detail`.",
        "",
        "## Retry and inclusion rule",
        "",
        "An infrastructure failure is re-run with the SAME seed and seating (new DB file,",
        "`-aN` suffix). A new seed would re-roll roles and break the planned balance.",
        "",
        "## Lineup, seeds, seating",
        "",
        f"Ruleset `{m['ruleset_id']}`, seed prefix `{m['seed_prefix']}`, "
        f"concurrency {m['concurrency']}.",
        "Models: " + ", ".join(f"`{s}`" for s in m["models"]),
        "",
        "| Game | Seed | Seats P01..P07 |",
        "|---|---|---|",
        seats,
        "",
        "## Environment",
        "",
        f"- git `{m['git']['git_sha']}`, dirty: {m['git']['git_dirty']}, "
        f"tracked diff sha256 `{m['git']['git_diff_sha256']}`",
        f"- uv.lock sha256 `{m['uv_lock_sha256']}`, litellm {m['environment']['litellm']}, "
        f"python {m['environment']['python']}",
        f"- gateway host `{m['gateway']['host']}`",
        f"- timeouts: configured {t['llm_timeout_seconds_configured']:g}s, adapter budget "
        f"{t['adapter_budget_seconds']:g}s, phase deadline {t['phase_deadline_seconds']:g}s, "
        f"re-asks {t['reask_invalid']}, seat failure limit {t['seat_failure_limit']}, "
        f"transport attempts {t['retry_max_attempts']}",
        f"- sampling: {m['sampling']}",
        "",
        "## Spend",
        "",
        f"Market-rate estimate from the LiteLLM price map, frozen as `{prices['version']}`.",
        "Subscription-routed calls cost $0 at the margin; the figure is market-equivalent.",
        "Unlisted models are NULL and flagged, never guessed: "
        + (", ".join(f"`{s}`" for s in unpriced) if unpriced else "none")
        + ".",
        "",
        "## Commands",
        "",
        f"    scripts/run-pilot.sh <this folder>\n"
        f"    padrino pilot-report --db <batch.db> --manifest {MANIFEST_FILE}",
        "",
    ]
    return "\n".join(lines)


def _pilot_env(m: Mapping[str, Any]) -> str:
    return (
        f"PILOT_GAMES={len(m['plan']['games'])}\n"
        f"PILOT_BASE_URL={m['gateway']['base_url']}\n"
        f"PILOT_TIMEOUT_S={int(m['timeouts']['llm_timeout_seconds_configured'])}\n"
        f"PILOT_CONCURRENCY={m['concurrency']}\n"
        f"PILOT_STOP_AFTER={m['stop_after_failed_attempts']}\n"
    )


def write_prereg(
    out_dir: Path,
    plan: Mapping[str, Any],
    *,
    base_url: str,
    concurrency: int = 3,
    timeout_s: float | None = None,
    settings: Settings | None = None,
    git: Mapping[str, Any] | None = None,
    today: date | None = None,
    now: datetime | None = None,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    """Write PREREG.md, manifest.json, plan.json, pilot.env and SHA256SUMS; refuse to overwrite."""
    if (out_dir / PREREG_FILE).exists():
        raise PilotError(f"{out_dir / PREREG_FILE} exists; a registration is never rewritten")
    when = now or datetime.now(UTC)
    root = repo_root or Path.cwd()
    manifest = build_manifest(
        plan,
        base_url=base_url,
        settings=settings or Settings(),
        git=git if git is not None else git_state(),
        today=today or when.date(),
        created_at=when.strftime("%Y-%m-%dT%H:%M:%SZ"),
        concurrency=concurrency,
        uv_lock_sha256=_file_sha256(root / "uv.lock"),
        timeout_s=timeout_s,
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / PLAN_FILE).write_text(
        json.dumps(plan, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    (out_dir / ENV_FILE).write_text(_pilot_env(manifest), encoding="utf-8")
    (out_dir / MANIFEST_FILE).write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    (out_dir / PREREG_FILE).write_text(render_prereg(manifest), encoding="utf-8")
    sums = "".join(f"{_file_sha256(out_dir / name)}  {name}\n" for name in FROZEN_FILES)
    (out_dir / SUMS_FILE).write_text(sums, encoding="utf-8")
    return manifest


def check_prereg(
    out_dir: Path,
    *,
    env: Mapping[str, str] | None = None,
    git: Mapping[str, Any] | None = None,
) -> list[str]:
    """Return what differs from the registration (empty list: the run may start)."""
    problems: list[str] = []
    try:
        manifest = json.loads((out_dir / MANIFEST_FILE).read_text(encoding="utf-8"))
        recorded = dict(
            line.split("  ", 1)[::-1] for line in (out_dir / SUMS_FILE).read_text().splitlines()
        )
    except (OSError, ValueError):
        return [f"no usable {MANIFEST_FILE} / {SUMS_FILE} in {out_dir}; register first"]
    for name in FROZEN_FILES:
        if _file_sha256(out_dir / name) != recorded.get(name):
            problems.append(f"{name} differs from {SUMS_FILE}")
    now_git = git if git is not None else git_state()
    for key in ("git_sha", "git_diff_sha256"):
        if now_git.get(key) != manifest["git"].get(key):
            problems.append(f"{key} differs from the registration")
    environment = env if env is not None else os.environ
    configured = manifest["timeouts"]["llm_timeout_seconds_configured"]
    got = environment.get("PADRINO_LLM_TIMEOUT_SECONDS")
    if got is None or float(got) != float(configured):
        problems.append(
            f"PADRINO_LLM_TIMEOUT_SECONDS must be {configured:g} (registered); got {got!r}"
        )
    return problems


# --------------------------------------------------------------------------- report


@dataclass(frozen=True)
class GateResult:
    name: str
    passed: bool
    value: str
    rule: str


def _connect(db: str) -> sqlite3.Connection:
    path = db.split("///", 1)[1] if "///" in db else db
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        conn.execute("SELECT 1 FROM games LIMIT 1")
    except sqlite3.OperationalError:
        # WAL files on some filesystems refuse mode=ro; the report runs after the games end.
        conn = sqlite3.connect(f"file:{path}?immutable=1", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _json(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return None
    return value


def pilot_report(db: str, manifest: Mapping[str, Any]) -> dict[str, Any]:
    """Compute every gate, the spend ledger and the failure attribution from the batch DB."""
    seeds = [g["seed"] for g in manifest["plan"]["games"]]
    gates = manifest["gates"]
    conn = _connect(db)
    try:
        marks = ",".join("?" * len(seeds))
        games = conn.execute(
            "SELECT id, game_seed, status, terminal_result, last_error_kind, failure_class,"
            " failure_seat, failure_detail, created_at FROM games"
            f" WHERE game_seed IN ({marks}) ORDER BY created_at",
            seeds,
        ).fetchall()
        by_seed: dict[str, list[sqlite3.Row]] = {}
        for g in games:
            by_seed.setdefault(g["game_seed"], []).append(g)
        counted: dict[str, sqlite3.Row] = {}
        for seed, attempts in by_seed.items():
            done = [a for a in attempts if a["status"] == "COMPLETED"]
            counted[seed] = (done or attempts)[-1]
        all_ids = [g["id"] for g in games]
        counted_ids = [g["id"] for g in counted.values()]

        completed = [g for g in counted.values() if g["status"] == "COMPLETED"]
        draws = sum(
            1 for g in completed if (_json(g["terminal_result"]) or {}).get("winner") == "DRAW"
        )

        trial_days = days = 0
        if counted_ids:
            cm = ",".join("?" * len(counted_ids))
            for row in conn.execute(
                f"SELECT payload FROM game_events WHERE event_type='NominationResolved'"
                f" AND game_id IN ({cm})",
                counted_ids,
            ):
                days += 1
                trial_days += 1 if (_json(row["payload"]) or {}).get("accused") else 0

        calls = _calls(conn, all_ids)
        parse = sum(1 for c in calls if c["status"] in _PARSE_STATUSES)
        parse_rate = parse / len(calls) if calls else 0.0
        share = trial_days / days if days else 0.0
        results = [
            GateResult(
                "completed",
                len(completed) >= gates["min_completed"],
                f"{len(completed)} of {len(seeds)}",
                f">= {gates['min_completed']} of {len(seeds)}",
            ),
            GateResult(
                "parse failures",
                parse_rate <= gates["max_parse_failure_rate"],
                f"{parse} of {len(calls)} calls ({parse_rate:.2%})",
                f"<= {gates['max_parse_failure_rate']:.0%}",
            ),
            GateResult(
                "draws",
                draws <= gates["max_draws"],
                f"{draws} of {len(seeds)}",
                f"<= {gates['max_draws']} of {len(seeds)}",
            ),
            GateResult(
                "trial days",
                days > 0 and share >= gates["min_trial_day_share"],
                f"{trial_days} of {days} days ({share:.0%})",
                f">= {gates['min_trial_day_share']:.0%}",
            ),
        ]
        return {
            "gates": results,
            "passed": all(r.passed for r in results),
            "planned": len(seeds),
            "seeds_run": len(by_seed),
            "attempts": len(games),
            "failures": _failures(conn, games),
            "spend": _spend(calls, manifest["prices"], by_seed, games),
            "memory": _memory(conn, all_ids),
        }
    finally:
        conn.close()


def _calls(conn: sqlite3.Connection, game_ids: Sequence[Any]) -> list[sqlite3.Row]:
    if not game_ids:
        return []
    marks = ",".join("?" * len(game_ids))
    return conn.execute(
        "SELECT l.game_id, mc.model_name AS model, l.status, l.input_tokens, l.output_tokens,"
        " l.reasoning_tokens, l.cached_tokens, l.cost_usd, l.price_basis"
        " FROM llm_calls l LEFT JOIN agent_builds ab ON ab.id = l.agent_build_id"
        " LEFT JOIN model_configs mc ON mc.id = ab.model_config_id"
        f" WHERE l.game_id IN ({marks})",
        list(game_ids),
    ).fetchall()


def _memory(conn: sqlite3.Connection, game_ids: Sequence[Any]) -> dict[str, int]:
    if not game_ids:
        return {"calls": 0, "with_memory": 0}
    marks = ",".join("?" * len(game_ids))
    row = conn.execute(
        "SELECT COUNT(*), SUM(COALESCE(json_extract(request_json, '$.your_private_memory'), '')"
        f" != '') FROM llm_calls WHERE game_id IN ({marks})",
        list(game_ids),
    ).fetchone()
    return {"calls": row[0], "with_memory": row[1] or 0}


def _seat_models(conn: sqlite3.Connection, game_id: Any) -> dict[str, str]:
    rows = conn.execute(
        "SELECT s.public_player_id AS seat, mc.model_name AS model FROM game_seats s"
        " LEFT JOIN agent_builds ab ON ab.id = s.agent_build_id"
        " LEFT JOIN model_configs mc ON mc.id = ab.model_config_id WHERE s.game_id = ?",
        (game_id,),
    ).fetchall()
    return {r["seat"]: r["model"] for r in rows}


def _failures(conn: sqlite3.Connection, games: Sequence[sqlite3.Row]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for g in games:
        if g["status"] == "COMPLETED":
            continue
        seat = g["failure_seat"]
        out.append(
            {
                "seed": g["game_seed"],
                "status": g["status"],
                "failure_class": g["failure_class"] or "unclassified",
                "seat": seat,
                "model": _seat_models(conn, g["id"]).get(seat) if seat else None,
                "detail": g["failure_detail"] or g["last_error_kind"],
            }
        )
    return out


def _spend(
    calls: Sequence[sqlite3.Row],
    prices: Mapping[str, Any],
    by_seed: Mapping[str, Sequence[sqlite3.Row]],
    games: Sequence[sqlite3.Row],
) -> dict[str, Any]:
    seed_of = {g["id"]: g["game_seed"] for g in games}
    per_game: dict[str, dict[str, Any]] = {}
    unpriced: dict[str, int] = {}
    reported = 0.0
    for c in calls:
        row = per_game.setdefault(
            seed_of.get(c["game_id"], "?"),
            {"calls": 0, "in": 0, "out": 0, "reasoning": 0, "cached": 0, "usd": 0.0},
        )
        row["calls"] += 1
        row["in"] += c["input_tokens"] or 0
        row["out"] += c["output_tokens"] or 0
        row["reasoning"] += c["reasoning_tokens"] or 0
        row["cached"] += c["cached_tokens"] or 0
        entry = price_entry(prices, c["model"] or "")
        usd = call_cost_usd(entry, c["input_tokens"], c["output_tokens"], c["cached_tokens"])
        if usd is not None:
            row["usd"] += usd
        elif entry is None:
            unpriced[c["model"] or "?"] = unpriced.get(c["model"] or "?", 0) + (
                (c["input_tokens"] or 0) + (c["output_tokens"] or 0)
            )
        if c["price_basis"] == "PROVIDER_RESPONSE_COST" and c["cost_usd"] is not None:
            reported += c["cost_usd"]
    total = {k: sum(r[k] for r in per_game.values()) for k in ("calls", "in", "out", "usd")}
    return {
        "price_table_version": prices["version"],
        "per_game": per_game,
        "total": total,
        "provider_reported_usd": reported,
        "unpriced_tokens_by_model": unpriced,
        "attempts_by_seed": {s: len(a) for s, a in by_seed.items()},
    }


def format_report(report: Mapping[str, Any], manifest: Mapping[str, Any]) -> str:
    lines = [f"PILOT REPORT  {manifest['ruleset_id']}  planned={report['planned']}"]
    lines.append(f"seeds run {report['seeds_run']}, attempts {report['attempts']}")
    for g in report["gates"]:
        lines.append(f"  {'PASS' if g.passed else 'FAIL'}  {g.name}: {g.value}  (rule {g.rule})")
    lines.append("OVERALL " + ("PASS" if report["passed"] else "FAIL"))
    lines.append("")
    lines.append("Failures (model = counts against the model; infrastructure = excluded)")
    if not report["failures"]:
        lines.append("  none")
    for f in report["failures"]:
        lines.append(
            f"  {f['seed']}  {f['status']}  class={f['failure_class']}  seat={f['seat']}"
            f"  model={f['model']}  detail={f['detail']}"
        )
    spend = report["spend"]
    lines.append("")
    lines.append(f"Spend (market-equivalent, prices {spend['price_table_version']})")
    for seed, r in sorted(spend["per_game"].items()):
        lines.append(
            f"  {seed}  calls={r['calls']}  in={r['in']}  out={r['out']}  "
            f"reasoning={r['reasoning']}  cached={r['cached']}  usd={r['usd']:.4f}"
        )
    t = spend["total"]
    lines.append(
        f"  TOTAL  calls={t['calls']}  in={t['in']}  out={t['out']}  usd={t['usd']:.4f}"
        f"  (provider-reported usd {spend['provider_reported_usd']:.4f})"
    )
    for model, tokens in spend["unpriced_tokens_by_model"].items():
        lines.append(f"  UNPRICED {model}: {tokens} tokens carry no price (NULL, not guessed)")
    m = report["memory"]
    lines.append("")
    lines.append(
        f"Memory delivered: {m['with_memory']} of {m['calls']} calls had a non-empty memory"
    )
    return "\n".join(lines)


__all__ = [
    "GateResult",
    "PilotError",
    "check_prereg",
    "default_gates",
    "format_report",
    "git_state",
    "pilot_report",
    "write_prereg",
]
