"""The context footprint in the index (A3 groups 3-5): turns and pieces written for sessions and their children,
replaced on re-index, written on the upgrade to parser version 18, and the token estimate."""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

from session_index import config, footprint
from session_index.indexer import PARSER_VERSION, SessionIndexer
from session_index.records import PieceRow, TurnRow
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


# --- The token estimate and unexplained growth (A3 D7) ---


def _turns(*sizes: int) -> list[TurnRow]:
    return [TurnRow(turn=i, ts=None, context_tokens=n) for i, n in enumerate(sizes, 1)]


def _piece(turn: int, size: int, kind: str = "tool_result", name: str | None = "Bash") -> PieceRow:
    return PieceRow(turn=turn, kind=kind, name=name, size=size)


def test_default_ratio() -> None:
    assert config.DEFAULTS.footprint_bytes_per_token == 2.5
    assert footprint.estimate(5_000, config.DEFAULTS.footprint_bytes_per_token) == 2_000


def test_estimate_rounds_half_up() -> None:
    assert [footprint.estimate(n, 2.5) for n in (5, 15, 4)] == [2, 6, 2]  # 2.0, 6.0, 1.6
    assert footprint.estimate(5, 2.0) == 3  # 2.5 rounds up, as Rust's f64::round does


def test_unexplained_growth() -> None:
    sizes = [1_000 * k for k in range(1, 7)] + [7_000]  # turn 7 is 1,000 larger than turn 6
    fp = footprint.build(_turns(*sizes), [_piece(7, 1_000), _piece(7, 500, "prompt", None)], 2.5, 10)
    assert fp.turns[6].growth == 1_000
    assert fp.turns[6].unexplained == 400  # 1,000 - 1,500 bytes / 2.5
    assert fp.turns[0].unexplained == 1_000  # turn 1 grows from zero


def test_estimate_rounds_the_total_once() -> None:
    fp = footprint.build(_turns(10), [_piece(1, 4), _piece(1, 4)], 2.5, 10)  # 3.2 rounded once, not 2 + 2
    assert fp.turns[0].unexplained == 7


def test_unexplained_blank_on_drop() -> None:
    fp = footprint.build(_turns(*range(1_000, 9_000, 1_000), 2_000), [_piece(9, 100)], 2.5, 10)
    turn9 = fp.turns[8]
    assert turn9.growth == -6_000
    assert turn9.unexplained is None
    assert [(s.first_turn, s.last_turn) for s in fp.segments] == [(1, 8), (9, 9)]
