import re
import sqlite3
from pathlib import Path

import pytest

from padrino.ops.ledger_export import MAX_STATEMENT_BYTES, export_d1


def _source(path: Path) -> None:
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE parent (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);
        CREATE TABLE child (
            id INTEGER PRIMARY KEY,
            parent_id INTEGER NOT NULL REFERENCES parent(id),
            note TEXT,
            score REAL,
            flag BOOLEAN,
            blob BLOB
        );
        CREATE VIEW child_names AS
            SELECT c.id, p.name FROM child c JOIN parent p ON p.id = c.parent_id;
        INSERT INTO parent (id, name) VALUES (1, 'it''s'), (2, 'plain');
        INSERT INTO child (id, parent_id, note, score, flag, blob)
            VALUES (1, 1, 'quote '' and ; semicolon', 0.5, 1, X'00FF'),
                   (2, 2, NULL, NULL, 0, NULL),
                   (3, 2, 'line\nbreak', -1.25, NULL, X'');
        """
    )
    conn.commit()
    conn.close()


def _load(db: Path, out: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db)
    conn.executescript((out / "schema.sql").read_text())
    for chunk in sorted(out.glob("data*.sql")):
        conn.executescript(chunk.read_text())
    return conn


def _counts(conn: sqlite3.Connection) -> dict[str, int]:
    tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    return {t: conn.execute(f'SELECT count(*) FROM "{t}"').fetchone()[0] for t in tables}


def test_export_round_trip_matches_source_counts(tmp_path: Path) -> None:
    src = tmp_path / "ledger.db"
    _source(src)
    out = tmp_path / "d1"

    report = export_d1(src, out)

    assert report.row_counts == {"parent": 2, "child": 3}
    dst = _load(tmp_path / "fresh.db", out)
    src_conn = sqlite3.connect(src)
    assert _counts(dst) == {t: _counts(src_conn)[t] for t in ("parent", "child")}
    assert dst.execute("SELECT note, blob, flag FROM child WHERE id=1").fetchone() == (
        "quote ' and ; semicolon",
        b"\x00\xff",
        1,
    )
    assert dst.execute("SELECT note FROM child WHERE id=3").fetchone() == ("line\nbreak",)
    assert dst.execute("SELECT name FROM parent WHERE id=1").fetchone() == ("it's",)
    dst.close()
    src_conn.close()


def test_reload_is_idempotent(tmp_path: Path) -> None:
    src = tmp_path / "ledger.db"
    _source(src)
    out = tmp_path / "d1"
    export_d1(src, out)

    dst = _load(tmp_path / "fresh.db", out)
    before = _counts(dst)
    for chunk in sorted(out.glob("data*.sql")):
        dst.executescript(chunk.read_text())
    assert _counts(dst) == before == {"parent": 2, "child": 3}
    dst.close()


def test_schema_has_tables_and_view_but_no_data(tmp_path: Path) -> None:
    src = tmp_path / "ledger.db"
    _source(src)
    out = tmp_path / "d1"
    export_d1(src, out)

    schema = (out / "schema.sql").read_text()
    assert "CREATE TABLE IF NOT EXISTS parent" in schema
    assert "CREATE VIEW IF NOT EXISTS child_names" in schema
    assert "INSERT" not in schema
    assert "INSERT OR IGNORE" in "".join(p.read_text() for p in out.glob("data*.sql"))


def test_statements_respect_size_cap(tmp_path: Path) -> None:
    src = tmp_path / "ledger.db"
    conn = sqlite3.connect(src)
    conn.execute("CREATE TABLE big (id INTEGER PRIMARY KEY, body TEXT)")
    conn.executemany(
        "INSERT INTO big (id, body) VALUES (?, ?)",
        [(i, "x" * 40_000) for i in range(1, 8)],
    )
    conn.commit()
    conn.close()
    out = tmp_path / "d1"

    report = export_d1(src, out, max_file_bytes=100_000)

    assert len(report.data_files) >= 2
    for chunk in out.glob("data*.sql"):
        for line in chunk.read_text().splitlines():
            assert len(line.encode()) < MAX_STATEMENT_BYTES
    assert _counts(_load(tmp_path / "fresh.db", out)) == {"big": 7}


def test_oversized_row_is_rejected(tmp_path: Path) -> None:
    src = tmp_path / "ledger.db"
    conn = sqlite3.connect(src)
    conn.execute("CREATE TABLE big (id INTEGER PRIMARY KEY, body TEXT)")
    conn.execute("INSERT INTO big VALUES (1, ?)", ("x" * (MAX_STATEMENT_BYTES + 10),))
    conn.commit()
    conn.close()

    with pytest.raises(ValueError, match="exceeds"):
        export_d1(src, tmp_path / "d1")


def test_refuses_non_empty_out_dir(tmp_path: Path) -> None:
    src = tmp_path / "ledger.db"
    _source(src)
    out = tmp_path / "d1"
    out.mkdir()
    (out / "stale.txt").write_text("x")

    with pytest.raises(FileExistsError):
        export_d1(src, out)


def test_no_transaction_or_pragma_statements_emitted(tmp_path: Path) -> None:
    src = tmp_path / "ledger.db"
    conn = sqlite3.connect(src)
    conn.executescript(
        """
        CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT);
        CREATE INDEX t_v ON t (v);
        INSERT INTO t VALUES (1, 'a');
        """
    )
    conn.close()
    out = tmp_path / "d1"
    export_d1(src, out)

    banned = re.compile(r"^\s*(BEGIN|COMMIT|END|ROLLBACK|SAVEPOINT|RELEASE|PRAGMA)\b", re.I | re.M)
    for name in ("schema.sql", *[p.name for p in out.glob("data*.sql")]):
        assert not banned.search((out / name).read_text()), name


def test_oversized_file_splits_into_numbered_chunks(tmp_path: Path) -> None:
    src = tmp_path / "ledger.db"
    conn = sqlite3.connect(src)
    conn.execute("CREATE TABLE big (id INTEGER PRIMARY KEY, body TEXT)")
    conn.executemany("INSERT INTO big VALUES (?, ?)", [(i, "x" * 1000) for i in range(1, 51)])
    conn.commit()
    conn.close()
    out = tmp_path / "d1"

    report = export_d1(src, out, max_file_bytes=10_000)

    assert len(report.data_files) > 1
    assert all(name.startswith("data-") for name in report.data_files)
    assert _counts(_load(tmp_path / "fresh.db", out)) == {"big": 50}


def test_single_file_is_named_data_sql(tmp_path: Path) -> None:
    src = tmp_path / "ledger.db"
    _source(src)
    out = tmp_path / "d1"

    report = export_d1(src, out)

    assert report.data_files == ["data.sql"]
    assert (out / "data.sql").is_file()
    assert "wrangler d1 execute" in (out / "load-d1.sh").read_text()
