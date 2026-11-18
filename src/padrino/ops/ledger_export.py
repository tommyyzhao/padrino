"""Export a SQLite ledger as D1-importable SQL: idempotent schema plus idempotent data.

Output is ``schema.sql`` (``CREATE ... IF NOT EXISTS``) and ``data.sql`` (one
``INSERT OR IGNORE`` per row). Transaction and PRAGMA statements are never emitted,
because D1 import rejects them. Data is literal SQL with no bound parameters, so the
100-parameter limit does not apply. Each statement is capped at
``MAX_STATEMENT_BYTES`` (D1's per-statement limit). Data is split into numbered files
only past ``max_file_bytes``.
"""

from __future__ import annotations

import math
import os
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MAX_STATEMENT_BYTES = 100_000
DEFAULT_MAX_FILE_BYTES = 50 * 1024 * 1024

_UNSUPPORTED = re.compile(
    r"^\s*(BEGIN|COMMIT|END|ROLLBACK|SAVEPOINT|RELEASE|PRAGMA)\b", re.IGNORECASE
)
_CREATE_PREFIX = re.compile(
    r"^(CREATE\s+(?:UNIQUE\s+)?(?:TABLE|INDEX|VIEW|TRIGGER))\s+", re.IGNORECASE
)

_LOAD_SCRIPT = """#!/usr/bin/env bash
# Load a padrino ledger export into Cloudflare D1. Usage: D1_DB=<name> ./load-d1.sh
set -euo pipefail
: "${{D1_DB:?set D1_DB to the D1 database name}}"
DIR="$(cd "$(dirname "$0")" && pwd)"
{commands}
"""


@dataclass(frozen=True)
class ExportReport:
    out_dir: Path
    data_files: list[str]
    row_counts: dict[str, int]
    skipped_schema_statements: int


def _lit(value: Any) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("non-finite REAL cannot be exported as SQL")
        return repr(value)
    if isinstance(value, bytes):
        return "X'" + value.hex() + "'"
    if isinstance(value, str):
        if "\x00" in value:
            raise ValueError("NUL byte in text value cannot be exported")
        return "'" + value.replace("'", "''") + "'"
    raise TypeError(f"unsupported SQLite value type: {type(value).__name__}")


def _table_order(conn: sqlite3.Connection) -> list[str]:
    """Tables sorted so every foreign-key parent precedes its children."""
    names = sorted(
        r[0]
        for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        if not r[0].startswith("sqlite_")
    )
    deps = {t: {r[2] for r in conn.execute(f'PRAGMA foreign_key_list("{t}")')} - {t} for t in names}
    ordered: list[str] = []
    while deps:
        ready = sorted(t for t, d in deps.items() if d <= set(ordered))
        if not ready:
            raise ValueError(f"foreign-key cycle among tables: {sorted(deps)}")
        ordered.extend(ready)
        for t in ready:
            del deps[t]
    return ordered


def _schema(conn: sqlite3.Connection) -> tuple[list[str], int]:
    """Idempotent DDL for tables, indexes, and views; unsupported statements dropped."""
    rows = conn.execute(
        "SELECT sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%' "
        "ORDER BY CASE type WHEN 'table' THEN 0 WHEN 'index' THEN 1 ELSE 2 END, name"
    ).fetchall()
    statements: list[str] = []
    skipped = 0
    for (sql,) in rows:
        if _UNSUPPORTED.match(sql):
            skipped += 1
            continue
        idempotent, hits = _CREATE_PREFIX.subn(r"\1 IF NOT EXISTS ", sql, count=1)
        if hits == 0:
            raise ValueError(f"unexpected schema statement, cannot make idempotent: {sql[:80]!r}")
        statements.append(idempotent + ";")
    return statements, skipped


class _DataWriter:
    def __init__(self, out_dir: Path, max_file_bytes: int) -> None:
        self._out = out_dir
        self._max = max_file_bytes
        self._buf: list[str] = []
        self._size = 0
        self._files: list[str] = []

    def add(self, stmt: str) -> None:
        size = len(stmt.encode("utf-8")) + 1
        if size > MAX_STATEMENT_BYTES:
            raise ValueError(f"statement of {size} bytes exceeds {MAX_STATEMENT_BYTES}")
        if self._buf and self._size + size > self._max:
            self._flush()
        self._buf.append(stmt)
        self._size += size

    def _flush(self) -> None:
        name = f"data-{len(self._files) + 1:04d}.sql"
        (self._out / name).write_text("\n".join(self._buf) + "\n", encoding="utf-8")
        self._files.append(name)
        self._buf = []
        self._size = 0

    def finish(self) -> list[str]:
        """Write the last file; a single file is named ``data.sql``."""
        if self._buf:
            self._flush()
        if self._files == ["data-0001.sql"]:
            (self._out / "data-0001.sql").rename(self._out / "data.sql")
            self._files = ["data.sql"]
        return self._files


def export_d1(
    src: Path,
    out: Path,
    *,
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
) -> ExportReport:
    """Write ``schema.sql``, ``data.sql`` (or split ``data-NNNN.sql``), and ``load-d1.sh``."""
    if not src.is_file():
        raise FileNotFoundError(f"ledger not found: {src}")
    if out.exists() and any(out.iterdir()):
        raise FileExistsError(f"export directory must be empty: {out}")
    out.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(src.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        schema, skipped = _schema(conn)
        (out / "schema.sql").write_text("".join(f"{s}\n" for s in schema), encoding="utf-8")

        writer = _DataWriter(out, max_file_bytes)
        row_counts: dict[str, int] = {}
        for table in _table_order(conn):
            cols = [r[1] for r in conn.execute(f'PRAGMA table_info("{table}")')]
            col_sql = ", ".join(f'"{c}"' for c in cols)
            prefix = f'INSERT OR IGNORE INTO "{table}" ({col_sql}) VALUES ('
            count = 0
            for row in conn.execute(f'SELECT {col_sql} FROM "{table}" ORDER BY rowid'):
                writer.add(prefix + ", ".join(_lit(v) for v in row) + ");")
                count += 1
            row_counts[table] = count
        data_files = writer.finish()
    finally:
        conn.close()

    script = out / "load-d1.sh"
    commands = "\n".join(
        f'wrangler d1 execute "$D1_DB" --remote --file "$DIR/{name}"'
        for name in ["schema.sql", *data_files]
    )
    script.write_text(_LOAD_SCRIPT.format(commands=commands), encoding="utf-8")
    os.chmod(script, 0o755)
    return ExportReport(
        out_dir=out,
        data_files=data_files,
        row_counts=row_counts,
        skipped_schema_statements=skipped,
    )
