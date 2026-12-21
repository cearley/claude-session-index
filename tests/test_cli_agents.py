"""`sessions agents <session>` (A2 D9): a session's subagents as a tree. The fixture set is tests/fixtures/subagents/
(its README lists each child)."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from session_index import agents_cli, cli
from session_index.indexer import SessionIndexer
from session_index.records import ChildRow

FIXTURES = Path(__file__).parent / "fixtures" / "subagents"
PROJECT = "-Users-testuser-work-demo-project"
SESSION = "5ab0c0de-0000-4000-8000-0000000000a2"


@pytest.fixture
def db(indexer: SessionIndexer, projects_root: Path) -> Path:
    shutil.copytree(FIXTURES / PROJECT, projects_root / PROJECT)
    indexer.index_incremental()
    return indexer.db_path


def _run(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], db: Path, *args: str
) -> tuple[object, str, str]:
    capsys.readouterr()
    monkeypatch.setattr(sys, "argv", ["sessions", "--db-path", str(db), *args])
    code: object = 0
    try:
        cli.main()
    except SystemExit as e:
        code = e.code
    out = capsys.readouterr()
    return code, out.out, out.err


def _line(out: str, agent_id_text: str) -> str:
    (line,) = [ln for ln in out.splitlines() if agent_id_text in ln]
    return line


def test_agents_tree(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], db: Path) -> None:
    code, out, err = _run(monkeypatch, capsys, db, "agents", SESSION[:8])
    assert (code, err) == (0, "")
    lines = out.splitlines()
    assert lines[0].endswith(f"({SESSION})")
    children = [ln for ln in lines[1:] if ln.strip()]
    assert len(children) == 9
    # a1f0001 (Explore: three Reads and the Agent call that starts a3f0003) is top level; a3f0003 is indented one
    # step under it.
    a1 = _line(out, "Find the parser")
    assert a1.startswith("  Explore · Find the parser · 4 tools · 2m · ")
    assert a1.endswith(" · 375 tokens · finished")  # under 1,000 printed whole
    a1_at = lines.index(a1)
    a3 = lines[a1_at + 1]
    assert a3.startswith("    ") and not a3.startswith("      ")
    assert all(not ln.startswith("    ") for ln in children if ln is not a3)
    # The team child shows its team; a child with no type shows `?`; every line has tokens.
    assert _line(out, "[team ux]").startswith("  general-purpose [team ux] · Draft the copy · ")
    assert any(ln.startswith("  ? · ") for ln in children)
    assert all(" tokens · " in ln for ln in children)


def _top_level(out: str) -> list[str]:
    """Each top-level line's task text (the second field)."""
    lines = out.splitlines()[1:]
    return [ln.split(" · ")[1] for ln in lines if ln.startswith("  ") and not ln.startswith("    ")]


TOP_LEVEL = [
    "Find the parser",
    "Survey the docs",
    "auth.py",
    "Plan the copy",
    "Rewrite the intro",
    "Draft the copy",
    "Check the links",
    "Summarize the changelog.",  # a9f0009 has no description, so its prompt
]


def test_tree_order_is_start_time_then_id(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], db: Path, indexer: SessionIndexer
) -> None:
    _, out, _ = _run(monkeypatch, capsys, db, "agents", SESSION)
    assert _top_level(out) == TOP_LEVEL
    # Two children starting together are ordered by agent id.
    indexer.conn.execute(
        "UPDATE session_subagents SET start_time = '2026-11-02T10:12:00.000Z' WHERE agent_id = 'a8f0008'"
    )
    indexer.conn.commit()
    _, out, _ = _run(monkeypatch, capsys, db, "agents", SESSION)
    assert _top_level(out)[-2:] == ["Check the links", "Summarize the changelog."]


def test_unindexed_parent_puts_child_at_top(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], db: Path, indexer: SessionIndexer
) -> None:
    indexer.conn.execute("UPDATE session_subagents SET parent_agent_id = 'gone' WHERE agent_id = 'a3f0003'")
    indexer.conn.commit()
    _, out, _ = _run(monkeypatch, capsys, db, "agents", SESSION)
    assert "Nested lookup" in _top_level(out)
    assert len(_top_level(out)) == 9


def test_completion_not_observed(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], db: Path) -> None:
    _, out, _ = _run(monkeypatch, capsys, db, "agents", SESSION)
    assert _line(out, "[team ux]").endswith(" · completion not observed")
    assert _line(out, "Check the links").endswith(" · failed")
    assert _line(out, "Rewrite the intro").endswith(" · stopped")


def test_tokens_and_minutes_formatted(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], db: Path, indexer: SessionIndexer
) -> None:
    key = f"{SESSION}/a1f0001"
    indexer.conn.execute("DELETE FROM session_models WHERE session_id = ?", (key,))
    indexer.conn.execute(
        "INSERT INTO session_models (session_id, model, messages, input_tokens, output_tokens,"
        " cache_creation_input_tokens, cache_read_input_tokens) VALUES (?, 'm', 1, 40000, 1000, 100, 100)",
        (key,),
    )
    indexer.conn.execute("UPDATE session_subagents SET active_minutes = 3 WHERE agent_key = ?", (key,))
    indexer.conn.commit()
    _, out, _ = _run(monkeypatch, capsys, db, "agents", SESSION)
    assert " · 4 tools · 3m · 41.2k tokens · " in _line(out, "Find the parser")


def test_unknown_session(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], db: Path) -> None:
    for unknown in ("ffffffff", "ffffffff-0000-4000-8000-000000000000", f"{SESSION}/a1f0001"):
        code, out, err = _run(monkeypatch, capsys, db, "agents", unknown)
        assert code not in (0, None), unknown
        assert out == ""
        assert unknown in err


def test_no_children(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], db: Path, indexer: SessionIndexer
) -> None:
    indexer.conn.execute("DELETE FROM session_subagents")
    indexer.conn.commit()
    code, out, _ = _run(monkeypatch, capsys, db, "agents", SESSION)
    assert code == 0
    assert out.splitlines()[-1] == "No subagents indexed for this session."


def test_agents_in_script_mode(db: Path, tmp_path: Path) -> None:
    script = Path(__file__).parent.parent / "session_index" / "cli.py"
    env = {
        "HOME": str(tmp_path),
        "PATH": "/usr/bin:/bin",
        "SESSION_INDEX_DB": str(db),
        "SESSION_INDEX_ARCHIVE": str(tmp_path / "script-archive"),
        "SESSION_INDEX_PROJECTS": str(tmp_path / "projects"),
        "SESSION_INDEX_TOPICS": str(tmp_path / "topics"),
    }
    out = subprocess.run(
        [sys.executable, str(script), "agents", SESSION[:8]], capture_output=True, text=True, env=env, cwd=tmp_path
    )
    assert out.returncode == 0, out.stderr
    assert "Explore · Find the parser · 4 tools · " in out.stdout


# --- The tree and the cells, on hand-built rows ---


def _row(agent_id: str, parent: str | None = None, **fields: object) -> ChildRow:
    base: dict[str, object] = {
        "agent_id": agent_id,
        "parent_agent_id": parent,
        "agent_type": "general-purpose",
        "team_name": None,
        "description": agent_id,
        "prompt": None,
        "start_time": "2026-11-02T10:00:00.000Z",
        "active_minutes": 1,
        "ended": "finished",
        "tool_calls": 0,
        "tokens": 0,
    }
    return ChildRow(**{**base, **fields})  # pyright: ignore[reportArgumentType]


def _shape(rows: list[ChildRow]) -> list[tuple[int, str]]:
    return [(depth, c.agent_id) for depth, c in agents_cli.tree(rows)]


def test_tree_nests_deep_and_keeps_sibling_order() -> None:
    rows = [_row("a"), _row("b", "a"), _row("c", "b"), _row("d", "a"), _row("e")]
    assert _shape(rows) == [(0, "a"), (1, "b"), (2, "c"), (1, "d"), (0, "e")]


def test_tree_prints_cycles_and_self_parents_at_top() -> None:
    rows = [_row("a", "b"), _row("b", "a"), _row("s", "s"), _row("c")]
    assert _shape(rows) == [(0, "s"), (0, "c"), (0, "a"), (1, "b")]
    assert sorted(c for _, c in _shape(rows)) == ["a", "b", "c", "s"]  # one line per child


def test_line_is_one_line_and_keeps_an_unknown_ending() -> None:
    line = agents_cli.child_line(_row("x", description=None, prompt="Do this:\n- one\n  - two", ended="later"))
    assert line == "general-purpose · Do this: - one - two · 0 tools · 1m · 0 tokens · later"


@pytest.mark.parametrize(
    ("n", "text"),
    [(999, "999"), (1000, "1.0k"), (41_200, "41.2k"), (999_949, "999.9k"), (999_950, "1.0M"), (1_300_000, "1.3M")],
)
def test_tokens(n: int, text: str) -> None:
    assert agents_cli.tokens(n) == text


def test_ties_by_agent_id_and_unreadable_last(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], db: Path, indexer: SessionIndexer
) -> None:
    # Re-insert a1f0001 so its rowid is last, then tie it with a9f0009: id order must still put it first.
    conn = indexer.conn
    conn.execute("CREATE TEMP TABLE keep AS SELECT * FROM session_subagents WHERE agent_id = 'a1f0001'")
    conn.execute("DELETE FROM session_subagents WHERE agent_id = 'a1f0001'")
    conn.execute("INSERT INTO session_subagents SELECT * FROM keep")
    conn.execute("UPDATE session_subagents SET start_time = '2026-11-02T10:12:00.000Z' WHERE agent_id = 'a1f0001'")
    conn.execute("UPDATE session_subagents SET start_time = NULL WHERE agent_id = 'a2f0002'")
    conn.commit()
    _, out, _ = _run(monkeypatch, capsys, db, "agents", SESSION)
    assert _top_level(out)[-3:] == ["Find the parser", "Summarize the changelog.", "Survey the docs"]
