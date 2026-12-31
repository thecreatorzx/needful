"""SQLite access. One process owns writes (see plan: single-process model)."""

import sqlite3
from importlib import resources
from pathlib import Path


def connect(path: str | Path) -> sqlite3.Connection:
    p = str(path)
    if p != ":memory:":
        Path(p).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(p, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute(
        "PRAGMA busy_timeout=5000"
    )  # a second connection (the job thread) waits for a short write instead of failing
    if p != ":memory:":
        conn.execute("PRAGMA journal_mode=WAL")
    return conn


def file_path(conn: sqlite3.Connection) -> str | None:
    """The database file behind a connection, or None for an in-memory database."""
    row = conn.execute("PRAGMA database_list").fetchone()
    return row["file"] or None


def migrate(conn: sqlite3.Connection) -> None:
    sql = resources.files("needful").joinpath("schema.sql").read_text(encoding="utf-8")
    conn.executescript(sql)
    conn.commit()


def tables(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
    return [r["name"] for r in rows]
