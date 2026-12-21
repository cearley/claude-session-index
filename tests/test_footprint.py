"""The context footprint in the index (A3 groups 3-4): turns and pieces written for sessions and their children,
replaced on re-index, written on the upgrade to parser version 18, and the token estimate."""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

from session_index.indexer import PARSER_VERSION, SessionIndexer
from tests.conftest import fixture_path
from tests.test_archive import archive_dir
from tests.test_archive_reads import move_away
from tests.test_subagents import FIXTURES, PROJECT, SESSION

__all__ = ["archive_dir"]  # fixture shared with test_archive.py

CHILD = f"{SESSION}/a1f0001"


def _tree(projects_root: Path) -> Path:
    shutil.copytree(FIXTURES / PROJECT, projects_root / PROJECT)
    return projects_root / PROJECT


def _count(conn: sqlite3.Connection, table: str, owner: str) -> int:
    return conn.execute(f"SELECT COUNT(*) FROM {table} WHERE session_id = ?", (owner,)).fetchone()[0]  # noqa: S608


def test_session_and_child_get_footprints(tmp_path: Path, projects_root: Path) -> None:
    _tree(projects_root)
    idx = SessionIndexer(db_path=tmp_path / "s.db", projects_dirs=[projects_root])
    idx.connect()
    try:
        idx.index_incremental()
        counts = {
            o: (_count(idx.conn, "session_turns", o), _count(idx.conn, "session_footprint", o))
            for o in (SESSION, CHILD)
        }
        assert all(turns > 0 and pieces > 0 for turns, pieces in counts.values()), counts
        idx.index_incremental(force=True)
        again = {
            o: (_count(idx.conn, "session_turns", o), _count(idx.conn, "session_footprint", o))
            for o in (SESSION, CHILD)
        }
        assert again == counts
    finally:
        idx.close()


def test_turn_rows_hold_usage(tmp_path: Path, projects_root: Path) -> None:
    _tree(projects_root)
    idx = SessionIndexer(db_path=tmp_path / "s.db", projects_dirs=[projects_root])
    idx.connect()
    try:
        idx.index_incremental()
        rows = idx.conn.execute(
            "SELECT turn, model, input_tokens, cache_read_tokens, cache_creation_tokens, output_tokens"
            " FROM session_turns WHERE session_id = ? ORDER BY turn",
            (SESSION,),
        ).fetchall()
        assert [r[0] for r in rows] == list(range(1, len(rows) + 1))
        # the fixture's first assistant message: usage input 10, cache-read 40, cache-creation 5, output 20
        assert tuple(rows[0])[1:] == ("claude-sonnet-5-20261001", 10, 40, 5, 20)
        seqs = [
            r[0]
            for r in idx.conn.execute("SELECT seq FROM session_footprint WHERE session_id = ? ORDER BY seq", (SESSION,))
        ]
        assert seqs == list(range(len(seqs)))
    finally:
        idx.close()


def test_upgrade_records_footprints(tmp_path: Path, projects_root: Path, archive_dir: Path) -> None:
    project = _tree(projects_root)
    archived = project / "events-session.jsonl"
    shutil.copy(fixture_path("events-session"), archived)
    db = tmp_path / "upgrade.db"
    idx = SessionIndexer(db_path=db, projects_dirs=[projects_root], archive_dir=archive_dir)
    idx.connect()
    idx.index_incremental()
    idx.close()
    move_away(archived, tmp_path)
    conn = sqlite3.connect(db)  # what a parser-17 release left: no footprint tables, every row stamped 17
    conn.executescript(
        "DROP TABLE session_turns; DROP TABLE session_footprint; PRAGMA user_version = 17; "
        "UPDATE sessions SET parser_version = 17;"
    )
    conn.close()
    idx = SessionIndexer(db_path=db, projects_dirs=[projects_root], archive_dir=archive_dir)
    idx.connect()
    try:
        assert idx.index_incremental()["indexed"] == 2
        versions = idx.conn.execute("SELECT parser_version FROM sessions").fetchall()
        assert [v[0] for v in versions] == [PARSER_VERSION, PARSER_VERSION] == [18, 18]
        for owner in (SESSION, CHILD, "events-session"):
            assert _count(idx.conn, "session_turns", owner) > 0, owner
    finally:
        idx.close()
