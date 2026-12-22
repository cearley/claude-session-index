"""Indexing subagent transcripts as children of their session (A2 D1, D2, D4): which files, the child rows, the
owner key, and the re-parse unit. The fixture set is tests/fixtures/subagents/ (its README lists each child)."""

from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from session_index import config, topic_capture
from session_index.indexer import PARSER_VERSION, SessionIndexer

FIXTURES = Path(__file__).parent / "fixtures" / "subagents"
PROJECT = "-Users-testuser-work-demo-project"
SESSION = "5ab0c0de-0000-4000-8000-0000000000a2"
ORPHAN = "0dd0c0de-0000-4000-8000-0000000000f1"
CHILDREN = {
    "a1f0001",
    "a2f0002",
    "a3f0003",
    "a4f0004",
    "a5f0005",
    "a6f0006",
    "aux-writer-7f0007ab",
    "a8f0008",
    "a9f0009",
}


@pytest.fixture
def tree(projects_root: Path) -> Path:
    """The fixture set copied into the tmp projects dir; returns the session's subagents folder."""
    shutil.copytree(FIXTURES / PROJECT, projects_root / PROJECT)
    return projects_root / PROJECT / SESSION / "subagents"


def _children(conn: sqlite3.Connection, session_id: str = SESSION) -> dict[str, sqlite3.Row]:
    rows = conn.execute("SELECT * FROM session_subagents WHERE session_id = ?", (session_id,)).fetchall()
    return {r["agent_id"]: r for r in rows}


def _uses(conn: sqlite3.Connection, owner: str, tool: str) -> int | None:
    row = conn.execute(
        "SELECT use_count FROM session_tools WHERE session_id = ? AND tool_name = ?", (owner, tool)
    ).fetchone()
    return None if row is None else row[0]


# --- Which subagent transcripts are indexed ---


def test_child_indexed_with_session(indexer: SessionIndexer, tree: Path) -> None:
    indexer.index_incremental()
    children = _children(indexer.conn)
    assert set(children) == CHILDREN
    row = children["a1f0001"]
    assert row["agent_key"] == f"{SESSION}/a1f0001"
    assert row["file_path"] == str(tree / "agent-a1f0001.jsonl")
    assert row["parser_version"] == PARSER_VERSION


def test_harness_agents_skipped(indexer: SessionIndexer, tree: Path) -> None:
    indexer.index_incremental()
    harness = ("aprompt_suggestion-ff01", "acompact-ff02", "aside_question-ff03")
    assert not set(harness) & set(_children(indexer.conn))
    owners = {r[0] for r in indexer.conn.execute("SELECT session_id FROM session_content")}
    assert not any(o.endswith(harness) for o in owners)


def test_only_agent_jsonl_files_are_children(indexer: SessionIndexer, tree: Path) -> None:
    (tree / "model-calls" / "agent-deep.jsonl").write_text((tree / "agent-a9f0009.jsonl").read_text())
    indexer.index_incremental()
    assert set(_children(indexer.conn)) == CHILDREN  # no .meta.json, .forked-skill.json, model-calls/ or deeper file


def test_orphan_folder_skipped(indexer: SessionIndexer, tree: Path) -> None:
    indexer.index_incremental()
    assert _children(indexer.conn, ORPHAN) == {}
    assert indexer.conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 1
    assert indexer.conn.execute("SELECT COUNT(*) FROM session_subagents").fetchone()[0] == len(CHILDREN)


# --- How a child links, and what its row records ---


def test_child_row_links(indexer: SessionIndexer, tree: Path) -> None:
    indexer.index_incremental()
    got = {
        aid: (r["agent_type"], r["description"], r["parent_agent_id"], r["team_name"], r["ended"])
        for aid, r in _children(indexer.conn).items()
    }
    assert got == {
        "a1f0001": ("Explore", "Find the parser", None, None, "finished"),
        "a2f0002": ("general-purpose", "Survey the docs", None, None, "finished"),
        "a3f0003": ("general-purpose", "Nested lookup", "a1f0001", None, "finished"),
        "a4f0004": ("skill:review", "auth.py", None, None, "finished"),
        "a5f0005": ("Plan", "Plan the copy", None, None, "finished"),
        "a6f0006": ("general-purpose", "Rewrite the intro", None, None, "stopped"),
        "aux-writer-7f0007ab": ("general-purpose", "Draft the copy", None, "ux", "not observed"),
        "a8f0008": ("general-purpose", "Check the links", None, None, "failed"),
        "a9f0009": (None, None, None, None, "not observed"),
    }


def test_unlinked_child_indexed(indexer: SessionIndexer, tree: Path) -> None:
    indexer.index_incremental()
    row = _children(indexer.conn)["a9f0009"]
    assert (row["agent_type"], row["description"], row["prompt"]) == (None, None, "Summarize the changelog.")


def test_nested_child_recorded_under_its_agent(indexer: SessionIndexer, tree: Path) -> None:
    indexer.index_incremental()
    assert _children(indexer.conn)["a3f0003"]["parent_agent_id"] == "a1f0001"


def test_nested_child_linked_through_its_agents_call(indexer: SessionIndexer, tree: Path) -> None:
    # Without metadata, a nested child's starting call is in its parent agent's transcript, not the session's.
    (tree / "agent-a3f0003.meta.json").unlink()
    indexer.index_incremental()
    row = _children(indexer.conn)["a3f0003"]
    assert (row["agent_type"], row["description"]) == ("general-purpose", "Nested lookup")


def test_child_row_records(indexer: SessionIndexer, tree: Path) -> None:
    indexer.index_incremental()
    row = _children(indexer.conn)["a1f0001"]
    assert row["prompt"] == "Find the transcript parser."
    assert row["start_time"] == "2026-11-02T10:01:00.000Z"
    assert row["end_time"] == "2026-11-02T10:03:50.000Z"
    assert row["active_minutes"] == 2  # 10:01:00 to 10:03:50, no idle gap
    assert (row["interrupts"], row["tool_errors"], row["ask_user_questions"]) == (0, 0, 0)
    assert row["model"] == "claude-sonnet-5-20261001"
    assert row["cc_version"] == "2.1.120"
    assert row["file_size"] == (tree / "agent-a1f0001.jsonl").stat().st_size
    assert row["mtime_ns"] == (tree / "agent-a1f0001.jsonl").stat().st_mtime_ns
    assert row["file_hash"]


def test_prompt_cut_to_300(indexer: SessionIndexer, tree: Path) -> None:
    indexer.index_incremental()
    assert len(_children(indexer.conn)["a5f0005"]["prompt"]) == 300


def test_child_facts_kept_apart(indexer: SessionIndexer, tree: Path) -> None:
    indexer.index_incremental()
    assert _uses(indexer.conn, SESSION, "Read") == 1
    assert _uses(indexer.conn, f"{SESSION}/a1f0001", "Read") == 3
    owners = {r[0] for r in indexer.conn.execute("SELECT DISTINCT session_id FROM session_models")}
    assert {SESSION, f"{SESSION}/a1f0001"} <= owners
    content = indexer.conn.execute(
        "SELECT content FROM session_content WHERE session_id = ? AND role = 'user'", (f"{SESSION}/a9f0009",)
    ).fetchone()
    assert "changelog" in content[0]


# --- How a child ended: unreadable ---


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any file")
def test_unreadable_child(indexer: SessionIndexer, tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    locked = tree / "agent-a9f0009.jsonl"
    locked.chmod(0)
    try:
        first = indexer.index_incremental()
        assert first["errors"] == 1
        row = _children(indexer.conn)["a9f0009"]
        assert (row["ended"], row["file_hash"]) == ("unreadable", None)
        assert _uses(indexer.conn, f"{SESSION}/a9f0009", "Read") is None
        assert "a9f0009" in capsys.readouterr().err
        second = indexer.index_incremental()
        assert (second["errors"], second["indexed"]) == (0, 0)  # not due again until the file changes
    finally:
        locked.chmod(0o644)


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any file")
def test_unreadable_child_keeps_its_old_row(indexer: SessionIndexer, tree: Path) -> None:
    indexer.index_incremental()
    locked = tree / "agent-a9f0009.jsonl"
    locked.chmod(0)
    try:
        assert indexer.index_incremental(force=True)["errors"] == 1
        row = _children(indexer.conn)["a9f0009"]
        assert row["ended"] == "not observed"
        assert row["file_hash"] is not None
    finally:
        locked.chmod(0o644)


# --- Children follow their session's re-parse ---


def test_unchanged_pass_parses_nothing(indexer: SessionIndexer, tree: Path) -> None:
    indexer.index_incremental()
    assert indexer.index_incremental()["indexed"] == 0


def test_new_child_reparses_session(indexer: SessionIndexer, tree: Path) -> None:
    late = tree / "agent-a9f0009.jsonl"
    held = late.read_bytes()
    late.unlink()
    indexer.index_incremental()
    assert "a9f0009" not in _children(indexer.conn)
    before = indexer.conn.execute("SELECT indexed_at FROM sessions").fetchone()[0]
    late.write_bytes(held)
    assert indexer.index_incremental()["indexed"] == 1
    assert "a9f0009" in _children(indexer.conn)
    assert indexer.conn.execute("SELECT indexed_at FROM sessions").fetchone()[0] != before


def test_changed_child_reparses(indexer: SessionIndexer, tree: Path) -> None:
    indexer.index_incremental()
    child = tree / "agent-a1f0001.jsonl"
    child.write_text(child.read_text() + child.read_text().splitlines()[-1] + "\n")
    assert indexer.index_incremental()["indexed"] == 1
    assert _children(indexer.conn)["a1f0001"]["file_size"] == child.stat().st_size


def test_stale_child_parser_version_reparses(indexer: SessionIndexer, tree: Path) -> None:
    indexer.index_incremental()
    indexer.conn.execute("UPDATE session_subagents SET parser_version = 1 WHERE agent_id = 'a2f0002'")
    indexer.conn.commit()
    assert indexer.index_incremental()["indexed"] == 1
    assert _children(indexer.conn)["a2f0002"]["parser_version"] == PARSER_VERSION


def test_gone_child_kept(indexer: SessionIndexer, tree: Path) -> None:
    indexer.index_incremental()
    (tree / "agent-a1f0001.jsonl").unlink()
    indexer.index_incremental(force=True)
    assert "a1f0001" in _children(indexer.conn)
    assert _uses(indexer.conn, f"{SESSION}/a1f0001", "Read") == 3


def test_index_session_indexes_children(indexer: SessionIndexer, tree: Path) -> None:
    assert indexer.index_session(session_id=SESSION[:8])
    assert set(_children(indexer.conn)) == CHILDREN


def test_hook_reindex_indexes_children(
    tmp_path: Path, projects_root: Path, tree: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = tmp_path / "hook.db"
    topics = tmp_path / "session-topics"
    topics.mkdir()
    monkeypatch.setattr(config, "get_projects_dirs", lambda: [projects_root])
    monkeypatch.setattr(config, "get_db_path", lambda *_: db)
    monkeypatch.setattr(config, "get_topics_dir", lambda *_: topics)
    monkeypatch.setattr(topic_capture, "STATE_FILE", tmp_path / "topic-capture-state.json")
    topic_capture.handle_session_end(SESSION)
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    try:
        assert set(_children(conn)) == CHILDREN
    finally:
        conn.close()


def test_children_indexed_in_script_mode(tmp_path: Path, projects_root: Path, tree: Path) -> None:
    pkg_dir = Path(__file__).parent.parent / "session_index"
    db = tmp_path / "script.db"
    code = f"""
import sys
sys.path.insert(0, {str(pkg_dir)!r})
from pathlib import Path
import indexer
idx = indexer.SessionIndexer(db_path=Path({str(db)!r}), projects_dirs=[Path({str(projects_root)!r})],
                             archive_dir=Path({str(tmp_path / "script-archive")!r}))
idx.connect()
idx.index_incremental()
print(idx.conn.execute("SELECT COUNT(*) FROM session_subagents").fetchone()[0])
idx.close()
"""
    env = {"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"}
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, cwd=tmp_path)
    assert out.returncode == 0, out.stderr
    assert out.stdout.split()[-1] == str(len(CHILDREN))


# --- Archive rebuild of children (D5) ---


def _archive_only(indexer: SessionIndexer, tree: Path, tmp_path: Path) -> None:
    """Index (which archives the session and its folder), then delete both sources."""
    indexer.index_incremental()
    transcript = tree.parent.parent / f"{SESSION}.jsonl"
    shutil.move(transcript, tmp_path / "gone.jsonl")
    shutil.move(tree.parent, tmp_path / "gone-folder")


def test_child_rebuilt_from_archive(indexer: SessionIndexer, tree: Path, tmp_path: Path) -> None:
    _archive_only(indexer, tree, tmp_path)
    indexer.conn.execute("UPDATE sessions SET parser_version = 1")
    indexer.conn.execute("UPDATE session_subagents SET parser_version = 1, agent_type = NULL")
    indexer.conn.execute("DELETE FROM session_tools")
    indexer.conn.commit()
    stats = indexer.index_incremental()
    assert (stats["indexed"], stats["errors"]) == (1, 0)
    children = _children(indexer.conn)
    assert set(children) == CHILDREN
    assert {r["parser_version"] for r in children.values()} == {PARSER_VERSION}
    assert children["a1f0001"]["agent_type"] == "Explore"  # its metadata came from the archive too
    assert children["a1f0001"]["file_path"] == str(tree / "agent-a1f0001.jsonl")  # the recorded path, not a temp one
    assert _uses(indexer.conn, f"{SESSION}/a1f0001", "Read") == 3
    assert _uses(indexer.conn, SESSION, "Read") == 1


def test_other_readers_refuse_a_child_copy(indexer: SessionIndexer, tree: Path, tmp_path: Path) -> None:
    from session_index import transcripts

    _archive_only(indexer, tree, tmp_path)
    child = tree / "agent-a1f0001.jsonl"
    meta = tree / "agent-a1f0001.meta.json"
    with transcripts.readable(indexer.db_path, child, quiet=True) as path:
        assert path is None
    with transcripts.readable(indexer.db_path, child, quiet=True, child=True) as path:
        assert (
            path is not None and path.read_bytes() == (tmp_path / "gone-folder" / "subagents" / child.name).read_bytes()
        )
    with transcripts.readable(indexer.db_path, meta, quiet=True, child=True) as path:
        assert path is not None
    for other in (tree / "model-calls" / "calls.jsonl.record", tree / "agent-a4f0004.forked-skill.json"):
        with transcripts.readable(indexer.db_path, other, quiet=True, child=True) as path:
            assert path is None, other


def test_upgrade_indexes_existing_children(indexer: SessionIndexer, tree: Path) -> None:
    """A DB last indexed at parser version 16 (no children yet) re-parses the unchanged session and indexes its
    children (A2 D6)."""
    assert PARSER_VERSION == 18
    for extra in tree.glob("agent-a[3-9]*"):
        extra.unlink()
    for extra in tree.glob("agent-aux-*"):
        extra.unlink()
    indexer.index_incremental()
    indexer.conn.execute("DELETE FROM session_subagents")
    for table in (
        "session_tools",
        "session_models",
        "session_content",
        "session_events",
        "session_activity",
        "session_turns",
        "session_footprint",
    ):
        indexer.conn.execute(f"DELETE FROM {table} WHERE session_id LIKE '%/%'")  # noqa: S608 - fixed names
    indexer.conn.execute("UPDATE sessions SET parser_version = 16")
    indexer.conn.commit()
    assert indexer.index_incremental()["indexed"] == 1
    assert indexer.conn.execute("SELECT parser_version FROM sessions").fetchone()[0] == PARSER_VERSION
    assert set(_children(indexer.conn)) == {"a1f0001", "a2f0002"}


def test_failed_child_write_rolls_back_the_unit(
    indexer: SessionIndexer, tree: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D4: a session and its children are one transaction, so a child write that fails leaves both as they were."""
    from session_index import index_writers

    indexer.index_incremental()
    before = {t: indexer.conn.execute(f"SELECT * FROM {t} ORDER BY 1, 2").fetchall() for t in _TABLES}  # noqa: S608
    real = index_writers.write_snapshots

    def failing(conn: sqlite3.Connection, owner: str, data: object) -> None:
        if "/" in owner:
            raise sqlite3.OperationalError("disk full")
        real(conn, owner, data)  # type: ignore[arg-type]

    monkeypatch.setattr(index_writers, "write_snapshots", failing)
    indexer.conn.execute("UPDATE sessions SET parser_version = 1")
    indexer.conn.commit()
    assert indexer.index_incremental()["errors"] == 1
    indexer.conn.execute("UPDATE sessions SET parser_version = ?", (PARSER_VERSION,))
    after = {t: indexer.conn.execute(f"SELECT * FROM {t} ORDER BY 1, 2").fetchall() for t in _TABLES}  # noqa: S608
    assert [list(map(tuple, before[t])) for t in _TABLES] == [list(map(tuple, after[t])) for t in _TABLES]


_TABLES = ("session_subagents", "session_tools", "session_models", "session_events")


def test_duplicate_environment_copy_is_not_due(indexer: SessionIndexer, tree: Path, tmp_path: Path) -> None:
    """A same-id session in a second projects dir, whose child files have other mtimes, doesn't make either copy
    due on every pass (as `_needs_reparse` leaves a same-id duplicate alone)."""
    second = tmp_path / "second-projects"
    shutil.copytree(tree.parent.parent, second / PROJECT)  # copytree keeps mtimes; then move them
    for child in (second / PROJECT / SESSION / "subagents").glob("agent-*.jsonl"):
        os.utime(child, (1, 1))
    indexer.projects_dirs = [tree.parent.parent.parent, second]
    indexer.index_incremental()
    assert indexer.index_incremental()["indexed"] == 0
