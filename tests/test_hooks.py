"""Hook activity in the index (A4 group 3): runs and guardrail hits written for sessions and their children, tied to
the event log, replaced on re-index, and written on the upgrade to parser version 19."""

from __future__ import annotations

import json
import shutil
import sqlite3
from dataclasses import replace
from pathlib import Path

import pytest

from session_index import hook_shape
from session_index.indexer import PARSER_VERSION, SessionIndexer
from session_index.records import Guardrails
from tests.conftest import fixture_path
from tests.test_archive import archive_dir
from tests.test_archive_reads import move_away
from tests.test_subagents import FIXTURES, PROJECT, SESSION

__all__ = ["archive_dir"]  # fixture shared with test_archive.py

CHILD = f"{SESSION}/a1f0001"
HOOKS = "hooks-session"


def add_hook_activity(project: Path) -> None:
    """Give the subagent fixture's child a hook run and a block, under a hook name no session fixture has."""
    name = "PreToolUse:Grep"
    run = {"type": "hook_success", "hookName": name, "hookEvent": "PreToolUse", "command": "log.sh"}
    failed = {"type": "tool_result", "tool_use_id": "zz", "is_error": True, "content": f"{name} hook error: no"}
    added = [
        {"type": "attachment", "attachment": run},
        {"type": "user", "message": {"role": "user", "content": [failed]}},
    ]
    with (project / SESSION / "subagents" / "agent-a1f0001.jsonl").open("a") as f:
        f.writelines(json.dumps(entry) + "\n" for entry in added)


def _tree(projects_root: Path) -> Path:
    """The subagent fixture's session, its child given hook activity, and the hooks fixture beside it."""
    project = projects_root / PROJECT
    shutil.copytree(FIXTURES / PROJECT, project)
    shutil.copy(fixture_path(HOOKS), project / f"{HOOKS}.jsonl")
    add_hook_activity(project)
    return project


def _index(db: Path, projects_root: Path, archive: Path | None = None) -> SessionIndexer:
    idx = SessionIndexer(db_path=db, projects_dirs=[projects_root], archive_dir=archive)
    idx.connect()
    return idx


def _rows(conn: sqlite3.Connection, query: str, owner: str) -> list[tuple[object, ...]]:
    return [tuple(r) for r in conn.execute(query, (owner,))]


RUNS = (
    "SELECT seq, hook_name, outcome, command, exit_code, duration_ms FROM session_hooks WHERE session_id=? ORDER BY seq"
)
HITS = (
    "SELECT g.seq, g.kind, g.hook_name, g.command, g.tool, g.source, g.followed_by, e.kind FROM session_guardrails g"
    " LEFT JOIN session_events e ON e.session_id = g.session_id AND e.seq = g.event_seq"
    " WHERE g.session_id=? ORDER BY g.seq"
)


def test_runs_and_hits_are_written_and_replaced(tmp_path: Path, projects_root: Path) -> None:
    _tree(projects_root)
    idx = _index(tmp_path / "s.db", projects_root)
    try:
        for force in (False, True):
            stats = idx.index_incremental(force=force)
            assert (stats["indexed"], stats["errors"]) == (2, 0)
            assert _rows(idx.conn, RUNS, HOOKS) == [
                (0, "PreToolUse:Bash", "ran", "log-call.sh", 0, 12),
                (1, "PostToolUse:Bash", "error", "missing.sh", 127, 7),
                (2, "Stop", "blocked", "stop-gate.sh", None, None),
                (3, "Stop", "ran", "notify.sh", None, 5),
            ]
            assert _rows(idx.conn, HITS, HOOKS) == [
                (0, "hook_block", "PreToolUse:Bash", 'bash "json-guard.sh"', "Bash", None, "interrupt", "hook_block"),
                (1, "denied", None, None, "Edit", "classifier", None, "denied"),
                (2, "hook_block", "Stop", "stop-gate.sh", None, None, None, None),
            ]
            assert _rows(idx.conn, RUNS, CHILD) == [(0, "PreToolUse:Grep", "ran", "log.sh", None, None)]
            assert [r[-1] for r in _rows(idx.conn, HITS, CHILD)] == ["hook_block"]
    finally:
        idx.close()


def test_reindex_removes_rows_the_transcript_lost(tmp_path: Path, projects_root: Path) -> None:
    transcript = _tree(projects_root) / f"{HOOKS}.jsonl"
    idx = _index(tmp_path / "s.db", projects_root)
    try:
        idx.index_incremental()
        transcript.write_text("".join(transcript.read_text().splitlines(keepends=True)[:4]))
        assert idx.index_incremental()["errors"] == 0
        assert [r[1] for r in _rows(idx.conn, RUNS, HOOKS)] == ["PreToolUse:Bash"]
        assert [r[1] for r in _rows(idx.conn, HITS, HOOKS)] == ["hook_block"]
    finally:
        idx.close()


@pytest.mark.parametrize("off_by", [1, -1])
def test_disagreeing_walks_warn_and_still_index(
    tmp_path: Path,
    projects_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    off_by: int,
) -> None:
    """A bug in one of the two walks costs the labels, not the session or the pass (D2)."""
    shutil.copytree(FIXTURES / PROJECT, projects_root / PROJECT)
    shutil.copy(fixture_path(HOOKS), projects_root / PROJECT / f"{HOOKS}.jsonl")
    real = hook_shape.guardrails

    def miscounted(entries: list[dict[str, object]], patterns: list[str]) -> Guardrails:
        found = real(entries, patterns)
        return replace(found, failed_results=found.failed_results + off_by) if found.hits else found

    monkeypatch.setattr(hook_shape, "guardrails", miscounted)
    idx = _index(tmp_path / "s.db", projects_root)
    try:
        assert idx.index_incremental()["indexed"] == 2
        err = capsys.readouterr().err.splitlines()
        assert len([line for line in err if HOOKS in line]) == 1
        kinds = [r[0] for r in _rows(idx.conn, "SELECT kind FROM session_events WHERE session_id=?", HOOKS)]
        assert kinds.count("error") == 3
        assert [r[-1] for r in _rows(idx.conn, HITS, HOOKS)] == [None, None, None]
    finally:
        idx.close()


def test_upgrade_records_hooks(tmp_path: Path, projects_root: Path, archive_dir: Path) -> None:
    project = _tree(projects_root)
    db = tmp_path / "upgrade.db"
    idx = _index(db, projects_root, archive_dir)
    idx.index_incremental()
    idx.close()
    move_away(project / f"{HOOKS}.jsonl", tmp_path)
    conn = sqlite3.connect(db)  # what a parser-18 release left: no hook tables, blocks logged as errors
    conn.executescript(
        "DROP TABLE session_hooks; DROP TABLE session_guardrails; PRAGMA user_version = 18; "
        "UPDATE session_events SET kind = 'error' WHERE kind IN ('hook_block', 'denied'); "
        "UPDATE sessions SET parser_version = 18; UPDATE session_subagents SET parser_version = 18;"
    )
    conn.close()
    idx = _index(db, projects_root, archive_dir)
    try:
        assert idx.index_incremental()["indexed"] == 2
        versions = idx.conn.execute("SELECT parser_version FROM sessions").fetchall()
        assert [v[0] for v in versions] == [PARSER_VERSION, PARSER_VERSION] == [19, 19]
        assert len(_rows(idx.conn, RUNS, HOOKS)) == 4
        assert [r[-1] for r in _rows(idx.conn, HITS, CHILD)] == ["hook_block"]
    finally:
        idx.close()
