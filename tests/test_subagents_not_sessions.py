"""Children are not sessions (A2 D7): every `cli_compare.sh` command prints the same whether or not the fixture
set's child files were indexed. Left out, as D7 says: `doctor format` (child sightings add values and move
samples) and `archive status`/`archive verify` (the child files are archived). Search finds a child's match under
its session (A2 D8, tests/test_search_subagents.py), so it is compared only on terms no child holds."""

from __future__ import annotations

import re
import shlex
import shutil
import sys
from pathlib import Path

import pytest

from session_index import cli
from session_index.indexer import SessionIndexer
from tests.test_hooks import add_hook_activity

REPO = Path(__file__).parent.parent
FIXTURES = Path(__file__).parent / "fixtures"
PROJECT = "-Users-testuser-work-demo-project"
SESSION = "5ab0c0de-0000-4000-8000-0000000000a2"
SKIPPED = ("doctor format", "archive status", "archive verify")
# The fixture children's day, which cli_compare's own windows (the last 30 days) don't reach.
EXTRA = (
    "hooks",
    "hooks --name PreToolUse",
    "postmortem hooks-session",
    "activity --from 2026-11-01 --to 2026-11-30 --by day,project --format json",
    "analytics --project demo-project",
    "cost --by day --days 400",
    "find --days 400 --tool Read",
    "files parsing.py",
    f"files --session {SESSION[:8]}",
    "search entry",
    "search entry --include-automated --context",
)


def _commands() -> list[str]:
    script = (REPO / "scripts" / "cli_compare.sh").read_text()
    block = re.search(r"cat >\"\$w/cmds\.plain\" <<'EOF'\n(.*?)\nEOF\n", script, re.DOTALL)
    assert block is not None, "cli_compare.sh's command list moved"
    values = {"@SID@": SESSION[:8], "@ENV@": "projects", "@CLIENT@": "none", "@PROJECT@": "demo-project"}
    values |= {"@FROM@": "2026-11-01", "@TO@": "2026-11-30"}
    commands = []
    for line in block.group(1).splitlines():
        for key, value in values.items():
            line = line.replace(key, value)
        if line and not line.startswith(SKIPPED):
            commands.append(line)
    return [*commands, *EXTRA]


COMMANDS = _commands()


@pytest.fixture(scope="module")
def dbs(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    """Two DBs indexed from the same projects dir: first with the child files, then after removing them."""
    root = tmp_path_factory.mktemp("not-sessions")
    projects = root / "projects"
    project = projects / PROJECT
    shutil.copytree(FIXTURES / "subagents" / PROJECT, project)
    for fixture in FIXTURES.glob("*.jsonl"):
        shutil.copy(fixture, project / fixture.name)
    add_hook_activity(project)
    paths = (root / "with.db", root / "without.db")
    for db in paths:
        idx = SessionIndexer(db_path=db, projects_dirs=[projects], archive_dir=root / f"{db.stem}-archive")
        idx.connect()
        idx.index_incremental()
        idx.close()
        shutil.rmtree(project / SESSION, ignore_errors=True)
    return paths


def _run(db: Path, command: str, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setattr(sys, "argv", ["sessions", "--db-path", str(db), *shlex.split(command)])
    code: object = 0
    try:
        cli.main()
    except SystemExit as e:
        code = e.code
    captured = capsys.readouterr()
    return f"exit {code}\n{captured.out}\n--- stderr\n{captured.err}"


TABLES = (
    "session_tools",
    "session_agents",
    "session_skills",
    "session_models",
    "session_files",
    "session_activity",
    "session_events",
    "session_turns",
    "session_footprint",
    "session_hooks",
    "session_guardrails",
    "session_content",
)


def test_the_fixture_set_has_children(dbs: tuple[Path, Path]) -> None:
    """The comparison can only catch a leak through a table the children have rows in, under names no session
    uses (a child-only tool, skill and agent type), so check that they do."""
    import sqlite3

    with_children, without = (sqlite3.connect(db) for db in dbs)
    try:
        assert with_children.execute("SELECT COUNT(*) FROM session_subagents").fetchone()[0] == 9
        assert without.execute("SELECT COUNT(*) FROM session_subagents").fetchone()[0] == 0
        for table in TABLES:
            child_rows = f"SELECT COUNT(*) FROM {table} WHERE session_id LIKE '%/%'"  # noqa: S608 - fixed names
            assert with_children.execute(child_rows).fetchone()[0] > 0, table
        for table, column, name in (
            ("session_skills", "skill_name", "child-only-skill"),
            ("session_agents", "agent_name", "child-only-agent"),
        ):
            owners = f"SELECT session_id FROM {table} WHERE {column} = ?"  # noqa: S608 - fixed names
            assert all("/" in r[0] for r in with_children.execute(owners, (name,))), name
    finally:
        with_children.close()
        without.close()


@pytest.mark.parametrize("command", COMMANDS)
def test_children_are_not_sessions(
    dbs: tuple[Path, Path], command: str, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(dbs[0].parent)
    with_children, without = (_run(db, command, capsys, monkeypatch) for db in dbs)
    assert with_children == without


def test_child_time_not_counted(
    dbs: tuple[Path, Path], capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A child's active minutes are recorded but never summed into a session's or a day's time."""
    import sqlite3

    conn = sqlite3.connect(dbs[0])
    try:
        child_minutes = conn.execute("SELECT SUM(active_minutes) FROM session_subagents").fetchone()[0]
        child_days = conn.execute("SELECT COUNT(*) FROM session_activity WHERE session_id LIKE '%/%'").fetchone()[0]
    finally:
        conn.close()
    assert child_minutes > 0 and child_days > 0  # the facts are there, under the child keys
    command = "activity --from 2026-11-01 --to 2026-11-30 --by day --format json"
    assert _run(dbs[0], command, capsys, monkeypatch) == _run(dbs[1], command, capsys, monkeypatch)
