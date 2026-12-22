"""`sessions postmortem <session>` (A4 D7) from the command line: the page's order, and what it refuses."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from session_index import postmortem_cli
from session_index.indexer import SessionIndexer
from tests.test_footprint_cli import _run as run
from tests.test_postmortem import SID, Transcript

SECTIONS = ["Skills", "MCP", "Hooks", "Guardrails", "Friction", "Footprint", "Compactions", "Subagents"]


@pytest.fixture
def db(indexer: SessionIndexer, project_dir: Path) -> Path:
    t = Transcript().user("Update the config").call("t1", "Skill", skill="tdd").call("t2", "mcp__m__x")
    t.hook("hook_success", "PreToolUse:Bash", command="log.sh").hook("hook_success", "Stop", command="notify.sh")
    t.call("t3", "Bash").failed("t3", "PreToolUse:Bash hook error: [guard.sh]: no").compact("auto").call("t4", "Read")
    (project_dir / f"{SID}.jsonl").write_text(t.text())
    (project_dir / f"{SID[:8]}-other.jsonl").write_text(Transcript().user("Another").text())
    folder = project_dir / SID / "subagents"
    folder.mkdir(parents=True)
    (folder / "agent-a1.jsonl").write_text(Transcript().user("Look around").text())
    indexer.index_incremental()
    return indexer.db_path


def test_sections_in_order(db: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    code, out, err = run(monkeypatch, capsys, db, "postmortem", SID[:12])
    assert (code, err) == (0, "")
    lines = out.splitlines()
    assert lines[0].endswith(f"({SID})")
    assert "Claude Code 2.1.353" in lines[1] and "2026-12-01 09:00" in lines[1]
    assert [line for line in lines[2:] if line and not line.startswith(" ")] == SECTIONS
    body = {title: lines[lines.index(title) + 1] for title in SECTIONS}
    expected = {
        "Skills": "tdd",
        "MCP": "m  1 call",
        "Hooks": "PreToolUse:Bash  1 ran",
        "Guardrails": "[guard.sh]",
        "Friction": "1 tool error",
        "Footprint": "tokens at the last of 4 turns",
        "Compactions": "auto",
        "Subagents": "a1: Look around",
    }
    assert {title for title, text in expected.items() if text not in body[title]} == set()


def test_ambiguous_prefix(db: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    code, out, err = run(monkeypatch, capsys, db, "postmortem", SID[:8])
    assert (code, out) == (1, "")
    assert SID in err and f"{SID[:8]}-other" in err


@pytest.mark.parametrize("session", ["nope", f"{SID}/a1", "00000000-0000-4000-8000-000000000000"])
def test_not_a_session(
    db: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], session: str
) -> None:
    code, out, err = run(monkeypatch, capsys, db, "postmortem", session)
    assert (code, out, err.strip()) == (1, "", f"No indexed session matches {session!r}.")


def test_does_not_migrate(
    db: Path, indexer: SessionIndexer, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    indexer.conn.executescript("DROP TABLE session_hooks; DROP TABLE session_guardrails; PRAGMA user_version = 18;")
    code, out, err = run(monkeypatch, capsys, db, "postmortem", SID)
    assert (code, out, err.strip()) == (1, "", postmortem_cli.NEEDS_INDEX)
    assert indexer.conn.execute("PRAGMA user_version").fetchone()[0] == 18


def test_script_mode(db: Path, tmp_path: Path) -> None:
    script = Path(postmortem_cli.__file__).parent / "cli.py"
    out = subprocess.run(
        [sys.executable, str(script), "--db-path", str(db), "postmortem", SID],
        capture_output=True,
        text=True,
        check=True,
        cwd=tmp_path,
        stdin=subprocess.DEVNULL,
    )
    assert "[guard.sh]" in out.stdout
