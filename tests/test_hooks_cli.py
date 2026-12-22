"""`sessions hooks` (A4 D6): one line per hook name, and with `--name`, its sessions and the commands that failed or
blocked. Rows are written straight to the tables; how they get there is tests/test_hooks.py's subject."""

from __future__ import annotations

import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from session_index import hooks_cli, schema
from session_index.indexer import SessionIndexer
from session_index.search_filters import period_cutoff
from tests.test_footprint_cli import _run as run

RECENT, OLD = period_cutoff(2), "2026-01-05T10:00:00"


class Rows:
    """Writes sessions, hook runs and hits; `seq` counts up over the whole DB."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        self.seq = 0

    def session(self, sid: str, start: str = RECENT, *, automated: int = 0) -> None:
        self.conn.execute(
            "INSERT INTO sessions (session_id, project, file_path, indexed_at, title_display, start_time, end_time,"
            " is_automated) VALUES (?, 'demo', '/x.jsonl', 'now', ?, ?, ?, ?)",
            (sid, f"Title {sid}", start, start, automated),
        )

    def run(self, sid: str, name: str, outcome: str = "ran", *, times: int = 1, **fields: object) -> None:
        for _ in range(times):
            self.seq += 1
            self.conn.execute(
                "INSERT INTO session_hooks (session_id, seq, ts, hook_event, hook_name, outcome, command, message)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    sid,
                    self.seq,
                    fields.get("ts", f"2026-12-01T10:00:{self.seq:02d}"),
                    name.split(":")[0],
                    name,
                    outcome,
                    fields.get("command"),
                    fields.get("message"),
                ),
            )

    def hit(self, sid: str, name: str | None, followed: str | None = None, command: str | None = None) -> None:
        self.seq += 1
        self.conn.execute(
            "INSERT INTO session_guardrails (session_id, seq, kind, hook_name, command, tool, followed_by)"
            " VALUES (?, ?, ?, ?, ?, 'Bash', ?)",
            (sid, self.seq, "hook_block" if name else "denied", name, command, followed),
        )

    def child(self, sid: str, agent_id: str) -> str:
        key = f"{sid}/{agent_id}"
        self.conn.execute(
            "INSERT INTO session_subagents (agent_key, session_id, agent_id, ended, file_path) VALUES (?, ?, ?, 'x', '/c')",
            (key, sid, agent_id),
        )
        return key


@pytest.fixture
def rows(indexer: SessionIndexer) -> Rows:
    return Rows(indexer.conn)


@pytest.fixture
def hooks(rows: Rows, indexer: SessionIndexer, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):  # noqa: ANN201 -- a local runner
    def go(*args: str) -> str:
        rows.conn.commit()
        code, out, err = run(monkeypatch, capsys, indexer.db_path, "hooks", *args)
        assert (code, err) == (0, "")
        return out

    return go


def table(out: str) -> dict[str, dict[str, int]]:
    """The summary table: each hook name's counts by column."""
    lines = out.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("Hook "))
    found: dict[str, dict[str, int]] = {}
    for line in lines[start + 1 :]:
        if not line.strip():
            break
        name, *counts = line.split()
        found[name] = {c: int(n.replace(",", "")) for c, n in zip(hooks_cli._COLUMNS, counts, strict=True)}
    return found


def section(out: str, heading: str) -> list[str]:
    lines = out.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(heading))
    body = lines[start + 1 :]
    return body[: body.index("")] if "" in body else body


def test_summary_line(rows: Rows, hooks) -> None:
    for sid, runs in (("s1", 6), ("s2", 3)):
        rows.session(sid)
        rows.run(sid, "PreToolUse:Bash", times=runs)
    rows.run("s2", "PreToolUse:Bash", "error")
    rows.hit("s1", "PreToolUse:Bash", "interrupt")
    rows.hit("s2", "PreToolUse:Bash")
    rows.hit("s2", None)  # a denial is no hook's
    assert table(hooks()) == {
        "PreToolUse:Bash": {
            "Runs": 10,
            "Context": 0,
            "Messages": 0,
            "Blocks": 2,
            "Followed": 1,
            "Errors": 1,
            "Cancelled": 0,
            "Stopped": 0,
            "Sessions": 2,
        }
    }


def test_each_outcome_has_its_column(rows: Rows, hooks) -> None:
    rows.session("s1")
    for outcome in ("ran", "context", "message", "blocked", "error", "cancelled", "stopped"):
        rows.run("s1", "Stop", outcome)
    counts = table(hooks())["Stop"]
    assert {c: n for c, n in counts.items() if n} == {
        "Runs": 3,
        "Context": 1,
        "Messages": 1,
        "Errors": 1,
        "Cancelled": 1,
        "Stopped": 1,
        "Sessions": 1,
    }


def test_order_and_a_hook_with_no_runs(rows: Rows, hooks) -> None:
    rows.session("s1")
    rows.run("s1", "PostToolUse:Bash", times=9)
    rows.run("s1", "PostToolUse:Edit", times=2)
    rows.run("s1", "Stop", "error")
    rows.hit("s1", "hook:tool.check")
    rows.hit("s1", "hook:tool.check")
    found = table(hooks())
    assert list(found) == ["hook:tool.check", "Stop", "PostToolUse:Bash", "PostToolUse:Edit"]
    assert (found["hook:tool.check"]["Runs"], found["hook:tool.check"]["Blocks"]) == (0, 2)


def test_name_matches_event(rows: Rows, hooks) -> None:
    rows.session("s1")
    rows.session("s2")
    for name in ("PreToolUse:Bash", "PreToolUse:Read", "PreToolUseX:Bash", "Stop"):
        rows.run("s1", name)
    rows.run("s2", "Stop")
    out = hooks("--name", "PreToolUse")
    assert set(table(out)) == {"PreToolUse:Bash", "PreToolUse:Read"}
    assert [line.split()[0] for line in section(out, "Sessions")] == ["s1"]
    assert set(table(hooks("--name", "PreToolUse:Read"))) == {"PreToolUse:Read"}


@pytest.mark.parametrize("name", ["PreToolUse%", "Pre_oolUse", "%"])
def test_name_wildcards_are_literal(rows: Rows, hooks, name: str) -> None:
    rows.session("s1")
    rows.run("s1", "PreToolUse:Bash")
    assert hooks("--name", name).strip() == hooks_cli.NO_HOOKS


def test_session_line_counts(rows: Rows, hooks) -> None:
    rows.session("s1")
    rows.run("s1", "Stop", times=4)
    for outcome in ("error", "error", "cancelled", "context", "blocked"):
        rows.run("s1", "Stop", outcome)
    for _ in range(3):
        rows.hit("s1", "Stop")
    (line,) = section(hooks("--name", "Stop"), "Sessions")
    assert line.split()[2:8] == ["7", "runs", "3", "blocks", "2", "errors"]


def test_top_limits_the_sessions(rows: Rows, hooks) -> None:
    for day in (1, 2, 3):
        rows.session(f"s{day}", f"2026-12-0{day}T10:00:00")
        rows.run(f"s{day}", "Stop")
    out = hooks("--name", "Stop", "--top", "1")
    listed = section(out, "Sessions")
    assert listed[0].split()[:2] == ["s3", "2026-12-03"]
    assert listed[1].strip().startswith("(2 more not listed")
    assert table(out)["Stop"]["Sessions"] == 3
    assert len(section(hooks("--name", "Stop"), "Sessions")) == 3


def test_top_needs_a_name(
    rows: Rows, indexer: SessionIndexer, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    rows.session("s1")
    rows.conn.commit()
    code, out, err = run(monkeypatch, capsys, indexer.db_path, "hooks", "--top", "3")
    assert (code, out) == (2, "")
    assert "--top goes only with --name" in err


def test_failing_commands(rows: Rows, hooks) -> None:
    rows.session("s1")
    name = "PostToolUse:Edit"
    rows.run("s1", name, "error", command="lint.sh", message="No such file\nmore", ts="2026-12-01T12:00:00")
    rows.run("s1", name, "error", command="lint.sh", message="older", times=2, ts="2026-12-01T11:00:00")
    rows.run("s1", name, "cancelled", command="slow.sh", message="timed out after 60000 ms")
    rows.run("s1", name, command="fine.sh")
    rows.run("s1", "Stop", "error", command="other.sh")
    assert [line.split() for line in section(hooks("--name", name), "Commands that failed")] == [
        ["3", "error", "lint.sh"],
        ["No", "such", "file"],
        ["1", "cancelled", "slow.sh"],
        ["timed", "out", "after", "60000", "ms"],
    ]


def test_blocking_commands(rows: Rows, hooks) -> None:
    rows.session("s1")
    for command in ("guard.sh", "guard.sh", None):
        rows.hit("s1", "PreToolUse:Bash", command=command)
    rows.hit("s1", "Stop", command="other.sh")
    out = hooks("--name", "PreToolUse:Bash")
    assert [line.split(None, 1) for line in section(out, "Commands that blocked")] == [
        ["2", "guard.sh"],
        ["1", "script not recorded"],
    ]
    assert "Commands that failed" not in out


def test_agents_adds_children(rows: Rows, hooks) -> None:
    rows.session("s1")
    child = rows.child("s1", "a1")
    rows.run("s1", "Stop")
    rows.run(child, "PreToolUse:Bash", "error", command="x.sh")
    rows.hit(child, "PreToolUse:Bash", command="guard.sh")
    assert set(table(hooks())) == {"Stop"}
    out = hooks("--agents", "--name", "PreToolUse")
    counts = table(out)["PreToolUse:Bash"]
    assert (counts["Runs"], counts["Blocks"], counts["Sessions"]) == (1, 1, 1)
    assert section(out, "Sessions")[0].split()[0] == "s1"
    assert "guard.sh" in out and "x.sh" in out


def test_window_and_automated(rows: Rows, hooks) -> None:
    rows.session("new")
    rows.session("old", OLD)
    rows.session("auto", automated=1)
    for sid in ("new", "old", "auto"):
        rows.run(sid, "Stop")
    assert table(hooks())["Stop"]["Sessions"] == 2
    assert table(hooks("--week"))["Stop"]["Sessions"] == 1
    assert table(hooks("--month"))["Stop"]["Sessions"] == 1
    assert table(hooks("--days", "3", "--include-automated"))["Stop"]["Sessions"] == 2


def test_nothing_recorded(rows: Rows, hooks) -> None:
    rows.session("s1")
    assert hooks().strip() == hooks_cli.NO_HOOKS


def test_old_db_reads_as_empty(
    indexer: SessionIndexer, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    indexer.conn.executescript(
        "INSERT INTO sessions (session_id, project, file_path, indexed_at) VALUES ('s', 'd', '/x', 'n');"
        "DROP TABLE session_hooks; DROP TABLE session_guardrails; PRAGMA user_version = 18;"
    )
    code, out, _ = run(monkeypatch, capsys, indexer.db_path, "hooks")
    assert (code, out.strip()) == (0, hooks_cli.NO_HOOKS)
    assert indexer.conn.execute("PRAGMA user_version").fetchone()[0] == 18 < schema.LATEST


def test_script_mode(rows: Rows, indexer: SessionIndexer, tmp_path: Path) -> None:
    rows.session("s1")
    rows.run("s1", "Stop")
    rows.conn.commit()
    script = Path(hooks_cli.__file__).parent / "cli.py"
    out = subprocess.run(
        [sys.executable, str(script), "--db-path", str(indexer.db_path), "hooks"],
        capture_output=True,
        text=True,
        check=True,
        cwd=tmp_path,
        stdin=subprocess.DEVNULL,
    )
    assert table(out.stdout)["Stop"]["Runs"] == 1
