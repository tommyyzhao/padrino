"""Pre-registration, guard, report gates, price table and the concurrent pilot driver script."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import stat
import subprocess
import sys
import textwrap
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from padrino.cli import app
from padrino.pilot import (
    PilotError,
    check_prereg,
    default_gates,
    format_report,
    pilot_report,
    write_prereg,
)
from padrino.pricing import call_cost_usd, freeze_price_table, price_entry
from padrino.settings import Settings
from padrino.showcase import build_batch_plan

REPO = Path(__file__).resolve().parents[1]
LINEUP = [
    "cc/claude-sonnet-5-5",
    "cc/claude-haiku-5-5",
    "cx/gpt-6-luna",
    "gcli/grok-4.7",
    "minimax/MiniMax-M3.1-Flash",
    "muse/muse-ember-1.0",
    "clinepass/cline-pass/deepseek-v4.1-flash",
]
FAKE_GIT = {"git_sha": "a" * 40, "git_dirty": False, "git_diff_sha256": "b" * 64}


def _plan(games: int = 10) -> dict[str, Any]:
    return build_batch_plan(LINEUP, games=games, ruleset_id="mini7_v2", seed_prefix="pilot-t")


def _register(folder: Path, games: int = 10) -> dict[str, Any]:
    return write_prereg(
        folder,
        _plan(games),
        base_url="http://127.0.0.1:20128/v1",
        timeout_s=300,
        settings=Settings(),
        git=FAKE_GIT,
        today=date(2026, 11, 19),
        now=datetime(2026, 11, 19, 12, 0, tzinfo=UTC),
        repo_root=REPO,
    )


def test_standard_gates_scale_from_ten_games() -> None:
    assert default_gates(10) == {
        "min_completed": 8,
        "max_parse_failure_rate": 0.02,
        "max_draws": 3,
        "min_trial_day_share": 0.6,
    }


def test_prereg_writes_the_frozen_files_with_every_required_field(tmp_path: Path) -> None:
    manifest = _register(tmp_path / "ev")
    folder = tmp_path / "ev"
    assert {p.name for p in folder.iterdir()} == {
        "PREREG.md",
        "manifest.json",
        "plan.json",
        "pilot.env",
        "SHA256SUMS",
    }
    text = (folder / "PREREG.md").read_text()
    for needle in (
        "Hypotheses",
        "at least 8 of 10 planned games COMPLETED",
        "at most 2% of llm_calls rows",
        "at most 3 of 10 games end in a DRAW",
        "at least 60% of days",
        "Stop launching games once 3 game attempts have failed",
        "a slow model timing out is",
        "infrastructure, not a model loss",
        "SAME seed and seating",
        "`pilot-t-g10`",
        "127.0.0.1:20128",
        "a" * 40,
        "phase deadline 300s",
    ):
        assert needle in text, needle
    for slug in LINEUP:
        assert f"`{slug}`" in text
    on_disk = json.loads((folder / "manifest.json").read_text())
    assert on_disk == json.loads(json.dumps(manifest))
    assert on_disk["git"] == FAKE_GIT and on_disk["gateway"]["host"] == "127.0.0.1:20128"
    assert on_disk["timeouts"]["llm_timeout_seconds_configured"] == 300
    assert on_disk["models"] == LINEUP and len(on_disk["plan"]["games"]) == 10
    assert "PADRINO_GATEWAY_API_KEY" not in json.dumps(on_disk)


def test_prereg_is_never_rewritten(tmp_path: Path) -> None:
    _register(tmp_path)
    with pytest.raises(PilotError, match="never rewritten"):
        _register(tmp_path)


def test_guard_passes_then_catches_edits_code_drift_and_timeout_drift(tmp_path: Path) -> None:
    _register(tmp_path)
    env = {"PADRINO_LLM_TIMEOUT_SECONDS": "300"}
    assert check_prereg(tmp_path, env=env, git=FAKE_GIT) == []
    assert any(
        "git_sha" in p
        for p in check_prereg(tmp_path, env=env, git={**FAKE_GIT, "git_sha": "c" * 40})
    )
    assert any("TIMEOUT" in p for p in check_prereg(tmp_path, env={}, git=FAKE_GIT))
    (tmp_path / "PREREG.md").write_text("edited")
    assert any("PREREG.md differs" in p for p in check_prereg(tmp_path, env=env, git=FAKE_GIT))
    assert check_prereg(tmp_path / "nope", env=env, git=FAKE_GIT)


def test_cli_batch_plan_prereg_dry_run(tmp_path: Path) -> None:
    result = CliRunner().invoke(
        app,
        [
            "batch-plan", "--models", ",".join(LINEUP), "--games", "10", "--ruleset", "mini7_v2",
            "--seed-prefix", "pilot-t", "--prereg", str(tmp_path / "ev"), "--timeout-s", "300",
        ],
    )  # fmt: skip
    assert result.exit_code == 0, result.output
    assert (tmp_path / "ev" / "PREREG.md").is_file() and (
        tmp_path / "ev" / "manifest.json"
    ).is_file()
    again = CliRunner().invoke(
        app,
        ["batch-plan", "--models", ",".join(LINEUP), "--games", "10", "--ruleset", "mini7_v2",
         "--seed-prefix", "pilot-t", "--prereg", str(tmp_path / "ev")],
    )  # fmt: skip
    assert again.exit_code == 1 and "never rewritten" in again.output


# ------------------------------------------------------------------------ prices


def test_price_table_is_explicit_dated_and_never_guesses() -> None:
    table = freeze_price_table(LINEUP, date(2026, 11, 19))
    assert table["version"].startswith("litellm-") and table["version"].endswith("@2026-11-19")
    sonnet = price_entry(table, "cc/claude-sonnet-5-5")
    assert sonnet is not None and sonnet.litellm_key == "claude-sonnet-5-5"
    assert price_entry(table, "clinepass/cline-pass/deepseek-v4.1-flash") is None
    assert price_entry(table, "somebody/unlisted-model") is None
    assert freeze_price_table(LINEUP, date(2026, 11, 19)) == table


def test_call_cost_prices_cached_tokens_and_returns_none_without_data() -> None:
    table = freeze_price_table(LINEUP, date(2026, 11, 19))
    entry = price_entry(table, "cc/claude-sonnet-5-5")
    assert call_cost_usd(entry, 1000, 100, 0) == pytest.approx(1000 * 2e-6 + 100 * 1e-5)
    assert call_cost_usd(entry, 1000, 100, 400) == pytest.approx(
        600 * 2e-6 + 400 * 1e-7 + 100 * 1e-5
    )
    assert call_cost_usd(None, 1000, 100, 0) is None
    assert call_cost_usd(entry, None, 100, 0) is None


# ------------------------------------------------------------------------ report


def _db(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE games (id TEXT, game_seed TEXT, status TEXT, terminal_result TEXT,
          last_error_kind TEXT, failure_class TEXT, failure_seat TEXT, failure_detail TEXT,
          created_at TEXT);
        CREATE TABLE game_events (game_id TEXT, event_type TEXT, payload TEXT);
        CREATE TABLE game_seats (game_id TEXT, public_player_id TEXT, agent_build_id TEXT);
        CREATE TABLE agent_builds (id TEXT, model_config_id TEXT);
        CREATE TABLE model_configs (id TEXT, model_name TEXT);
        CREATE TABLE llm_calls (game_id TEXT, agent_build_id TEXT, status TEXT, input_tokens INT,
          output_tokens INT, reasoning_tokens INT, cached_tokens INT, cost_usd REAL,
          price_basis TEXT, request_json TEXT);
        """
    )
    return conn


def _game(
    conn: sqlite3.Connection,
    n: int,
    status: str = "COMPLETED",
    winner: str | None = "TOWN",
    trials: tuple[bool, ...] = (True, True),
    **failure: str,
) -> None:
    gid = f"g{n}"
    conn.execute(
        "INSERT INTO games VALUES (?,?,?,?,?,?,?,?,?)",
        (
            gid, f"pilot-t-g{n:02d}", status, json.dumps({"winner": winner}) if winner else None,
            failure.get("kind"), failure.get("cls"), failure.get("seat"), failure.get("detail"),
            f"2026-11-19T00:00:{n:02d}",
        ),
    )  # fmt: skip
    for accused in trials:
        conn.execute(
            "INSERT INTO game_events VALUES (?,?,?)",
            (gid, "NominationResolved", json.dumps({"accused": "P01" if accused else None})),
        )
    if not conn.execute("SELECT 1 FROM model_configs").fetchone():
        conn.execute("INSERT INTO model_configs VALUES ('mc1','cc/claude-sonnet-5-5')")
        conn.execute("INSERT INTO agent_builds VALUES ('ab1','mc1')")
    conn.execute("INSERT INTO game_seats VALUES (?,?,?)", (gid, "P03", "ab1"))
    for _ in range(50):
        conn.execute(
            "INSERT INTO llm_calls VALUES (?,?,?,?,?,?,?,?,?,?)",
            (gid, "ab1", "ok", 1000, 100, 10, 0, None, None, '{"your_private_memory": "x"}'),
        )


def _gate(report: dict[str, Any], name: str) -> bool:
    return bool(next(g.passed for g in report["gates"] if g.name == name))


def test_report_passes_a_healthy_batch_and_prices_unlisted_models_as_null(tmp_path: Path) -> None:
    manifest = _register(tmp_path / "ev")
    db = tmp_path / "b.db"
    conn = _db(db)
    for n in range(1, 11):
        _game(conn, n, winner="DRAW" if n <= 3 else "TOWN")
    conn.commit()
    report = pilot_report(str(db), manifest)
    assert report["passed"] and all(g.passed for g in report["gates"])
    assert report["spend"]["total"]["usd"] == pytest.approx(10 * 50 * (1000 * 2e-6 + 100 * 1e-5))
    text = format_report(report, manifest)
    assert "OVERALL PASS" in text and "PASS  completed: 10 of 10" in text
    assert report["memory"] == {"calls": 500, "with_memory": 500}


def test_each_gate_fails_on_its_own(tmp_path: Path) -> None:
    manifest = _register(tmp_path / "ev")

    def run(**kw: Any) -> dict[str, Any]:
        db = tmp_path / f"{len(list(tmp_path.glob('*.db')))}.db"
        conn = _db(db)
        for n in range(1, 11):
            _game(conn, n, **kw.get(f"g{n}", {}))
        conn.commit()
        for stmt in kw.get("sql", []):
            conn.execute(stmt)
            conn.commit()
        return pilot_report(str(db), manifest)

    fail = {"status": "FAILED", "winner": None, "kind": "seat_unresponsive", "cls": "infrastructure",
            "seat": "P03", "detail": "provider_timeout"}  # fmt: skip
    r = run(g1=fail, g2=fail, g3=fail)
    assert not _gate(r, "completed") and not r["passed"]
    assert [f["failure_class"] for f in r["failures"]] == ["infrastructure"] * 3
    assert r["failures"][0]["model"] == "cc/claude-sonnet-5-5"
    r = run(**{f"g{n}": {"winner": "DRAW"} for n in range(1, 5)})
    assert not _gate(r, "draws") and _gate(r, "completed")
    r = run(**{f"g{n}": {"trials": (False, False, True)} for n in range(1, 11)})
    assert not _gate(r, "trial days")
    r = run(sql=["UPDATE llm_calls SET status='schema_violation' WHERE rowid % 25 = 0"])
    assert not _gate(r, "parse failures")
    r = run(sql=["UPDATE llm_calls SET status='schema_violation' WHERE rowid % 100 = 0"])
    assert _gate(r, "parse failures")  # 1% <= 2%


def test_a_retried_seed_counts_once_with_the_completed_attempt(tmp_path: Path) -> None:
    manifest = _register(tmp_path / "ev", games=2)
    db = tmp_path / "b.db"
    conn = _db(db)
    _game(conn, 1, status="FAILED", winner=None, kind="seat_unresponsive", cls="infrastructure")
    conn.execute("UPDATE games SET id='g1a', created_at='2026-11-19T00:00:00'")  # earlier attempt
    conn.execute("UPDATE game_events SET game_id='g1a'")
    conn.execute("UPDATE llm_calls SET game_id='g1a'")
    conn.execute("UPDATE game_seats SET game_id='g1a'")
    _game(conn, 1)
    _game(conn, 2)
    conn.commit()
    report = pilot_report(str(db), manifest)
    assert report["seeds_run"] == 2 and report["attempts"] == 3
    assert next(g.value for g in report["gates"] if g.name == "completed") == "2 of 2"
    assert len(report["failures"]) == 1  # the failed attempt is still reported


def test_cli_pilot_report_exit_code_and_output(tmp_path: Path) -> None:
    manifest = _register(tmp_path / "ev")
    db = tmp_path / "b.db"
    conn = _db(db)
    for n in range(1, 11):
        _game(conn, n)
    conn.commit()
    ok = CliRunner().invoke(
        app, ["pilot-report", "--db", str(db), "--manifest", str(tmp_path / "ev" / "manifest.json")]
    )
    assert ok.exit_code == 0 and "OVERALL PASS" in ok.output
    assert manifest["gates"]["min_completed"] == 8


# -------------------------------------------------------------------- run-pilot.sh

_STUB = textwrap.dedent(
    '''
    """Test stand-in for ``padrino``: the real CLI, but ``showcase`` runs the mock adapter."""
    import asyncio, os, sys
    from pathlib import Path

    argv = sys.argv[1:]
    if argv[0] != "showcase":
        from padrino.cli import app
        app()
        sys.exit(0)

    def opt(name):
        return argv[argv.index(name) + 1]

    index = int(opt("--game-index"))
    db_url = opt("--db-url")
    log = Path(os.environ["STUB_LOG"])
    with log.open("a") as fh:
        fh.write(f"{index} {Path(db_url).name} {os.environ.get('PADRINO_LLM_TIMEOUT_SECONDS')}\\n")
    if os.environ.get("STUB_FAIL_ALWAYS") == "1" or (
        index == int(os.environ.get("STUB_FAIL_INDEX", "-1")) and "-a" not in Path(db_url).name
    ):
        sys.exit(75)
    from padrino.llm.mock import NoopMockAdapter
    from padrino.showcase import load_batch_game, run_showcase
    models, seed, ruleset_id = load_batch_game(Path(opt("--plan")), index)
    asyncio.run(run_showcase(models, db_url=db_url, seed=seed, ruleset_id=ruleset_id,
                             adapter_factory=lambda _a: NoopMockAdapter()))
    '''
)


@pytest.fixture
def pilot_folder(tmp_path: Path) -> Path:
    folder = tmp_path / "ev"
    plan = build_batch_plan(LINEUP, games=5, ruleset_id="mini7_v2", seed_prefix="pilot-t")
    write_prereg(folder, plan, base_url="http://127.0.0.1:20128/v1", timeout_s=300, repo_root=REPO)
    return folder


def _run_script(
    folder: Path, tmp_path: Path, **extra: str
) -> tuple[subprocess.CompletedProcess[str], list[list[str]]]:
    stub = tmp_path / "padrino_stub.py"
    stub.write_text(_STUB)
    log = tmp_path / "stub.log"
    # The pilot env file pins the registered values; shrink only what makes the test slow.
    env = {
        **os.environ,
        "PADRINO_BIN": f"{sys.executable} {stub}",
        "PILOT_STAGGER_S": "0",
        "PADRINO_PILOT_NO_KEY_CHECK": "1",
        "STUB_LOG": str(log),
        **extra,
    }
    done = subprocess.run(
        ["bash", str(REPO / "scripts" / "run-pilot.sh"), str(folder)],
        capture_output=True, text=True, env=env, cwd=REPO, timeout=300, check=False,
    )  # fmt: skip
    calls = [line.split() for line in log.read_text().splitlines()] if log.exists() else []
    return done, calls


@pytest.mark.skipif(shutil.which("xargs") is None, reason="needs xargs")
def test_run_pilot_runs_games_in_parallel_into_one_db_per_game_then_ingests_and_reports(
    pilot_folder: Path, tmp_path: Path
) -> None:
    assert os.stat(REPO / "scripts" / "run-pilot.sh").st_mode & stat.S_IXUSR
    done, calls = _run_script(pilot_folder, tmp_path)
    assert done.returncode in (0, 2), done.stderr[-2000:]  # 2: a gate failed (mock = all draws)
    assert sorted(c[0] for c in calls) == ["0", "1", "2", "3", "4"]
    assert {c[2] for c in calls} == {"300"}  # the registered timeout reaches every game
    dbs = sorted(p.name for p in (pilot_folder / "games").glob("*.db"))
    assert dbs == [f"g{i}.db" for i in range(5)]
    report = (pilot_folder / "REPORT.txt").read_text()
    assert "PILOT REPORT  mini7_v2  planned=5" in report and "completed: 5 of 5" in report
    with sqlite3.connect(pilot_folder / "batch.db") as conn:
        assert conn.execute("SELECT COUNT(*) FROM games").fetchone()[0] == 5
        assert conn.execute("SELECT COUNT(DISTINCT game_seed) FROM games").fetchone()[0] == 5
    assert (pilot_folder / "SHA256SUMS.results").stat().st_size > 0
    assert len((pilot_folder / "results.tsv").read_text().splitlines()) == 5


@pytest.mark.skipif(shutil.which("xargs") is None, reason="needs xargs")
def test_run_pilot_retries_infrastructure_failures_with_the_same_seed(
    pilot_folder: Path, tmp_path: Path
) -> None:
    done, calls = _run_script(pilot_folder, tmp_path, STUB_FAIL_INDEX="2")
    assert done.returncode in (0, 2), done.stderr[-2000:]
    game2 = [c[1] for c in calls if c[0] == "2"]
    assert game2 == ["g2.db", "g2-a1.db"]  # same plan index (same seed), fresh DB file
    assert (pilot_folder / "games" / "g2-a1.db").is_file()
    assert not (pilot_folder / "games" / "g2.db").exists()


@pytest.mark.skipif(shutil.which("xargs") is None, reason="needs xargs")
def test_run_pilot_stops_launching_after_the_registered_failure_budget(
    pilot_folder: Path, tmp_path: Path
) -> None:
    done, calls = _run_script(pilot_folder, tmp_path, STUB_FAIL_ALWAYS="1", PILOT_RETRIES="0")
    assert done.returncode != 0
    # Budget 3: three attempts ran and failed; the remaining games were skipped, not run.
    assert len(calls) == 3
    rows = [r.split("\t") for r in (pilot_folder / "results.tsv").read_text().splitlines()]
    assert sorted(r[2] for r in rows) == ["75", "75", "75", "skipped", "skipped"]


def test_run_pilot_refuses_when_the_registration_does_not_match(
    pilot_folder: Path, tmp_path: Path
) -> None:
    (pilot_folder / "PREREG.md").write_text("tampered")
    done, calls = _run_script(pilot_folder, tmp_path)
    assert done.returncode == 1 and not calls
    assert "registration mismatch" in done.stderr
