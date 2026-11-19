"""Reporting ledger migration: model key, run metadata, match_performances view."""

from __future__ import annotations

import sqlite3
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from tests.db._heads import EXPECTED_HEAD

REPO_ROOT = Path(__file__).resolve().parents[2]
ALEMBIC_INI = REPO_ROOT / "alembic.ini"

GAME_COLUMNS = {
    "git_sha",
    "git_dirty",
    "gateway_base_host",
    "gateway_headers",
    "valid_for_stats",
    "valid_for_stats_reason",
    "failure_class",
    "failure_seat",
    "failure_detail",
}
CALL_COLUMNS = {
    "served_model",
    "reasoning_tokens",
    "cached_tokens",
    "finish_reason",
    "attempt_index",
    "request_sha256",
}
SEAT_COLUMNS = {"params_sent", "reasoning_effort", "served_model"}


@pytest.fixture
def sqlite_db(monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "padrino_test.db"
        monkeypatch.setenv("PADRINO_DB_URL", f"sqlite+aiosqlite:///{db_path}")
        yield db_path


def _config() -> Config:
    config = Config(str(ALEMBIC_INI))
    config.set_main_option("script_location", str(REPO_ROOT / "src/padrino/db/migrations"))
    return config


def _columns(path: Path, table: str) -> set[str]:
    with sqlite3.connect(path) as connection:
        return {str(row[1]) for row in connection.execute(f"PRAGMA table_info({table})")}


def _tables_and_views(path: Path) -> set[str]:
    with sqlite3.connect(path) as connection:
        return {
            str(row[0])
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type IN ('table','view')"
            )
        }


def test_0076_adds_ledger_metadata_and_view_and_round_trips(sqlite_db: Path) -> None:
    config = _config()
    script = ScriptDirectory.from_config(config)

    assert script.get_heads() == [EXPECTED_HEAD]
    assert script.get_revision("0076").down_revision == "0075"

    command.upgrade(config, "0075")
    assert "match_performances" not in _tables_and_views(sqlite_db)
    assert GAME_COLUMNS.isdisjoint(_columns(sqlite_db, "games"))
    assert SEAT_COLUMNS.isdisjoint(_columns(sqlite_db, "game_seats"))
    assert CALL_COLUMNS.isdisjoint(_columns(sqlite_db, "llm_calls"))

    command.upgrade(config, "0076")
    assert "reporting_names" not in _tables_and_views(sqlite_db)
    assert "reporting_name" not in _columns(sqlite_db, "match_performances")
    assert "match_performances" in _tables_and_views(sqlite_db)
    assert GAME_COLUMNS.issubset(_columns(sqlite_db, "games"))
    assert SEAT_COLUMNS.issubset(_columns(sqlite_db, "game_seats"))
    assert CALL_COLUMNS.issubset(_columns(sqlite_db, "llm_calls"))
    assert {"failure_class", "is_failure_seat"} <= _columns(sqlite_db, "match_performances")

    command.downgrade(config, "0075")
    assert "match_performances" not in _tables_and_views(sqlite_db)
    assert GAME_COLUMNS.isdisjoint(_columns(sqlite_db, "games"))
    assert SEAT_COLUMNS.isdisjoint(_columns(sqlite_db, "game_seats"))
    assert CALL_COLUMNS.isdisjoint(_columns(sqlite_db, "llm_calls"))
