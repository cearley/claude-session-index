"""`sessions footprint <session>` (A3 D8, D9): one session's turns and the pieces that filled its context. Sessions
are built from entries in the shapes `tests/test_footprint_shape.py` copies from live transcripts, then indexed."""

from __future__ import annotations

import json
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from session_index import cli
from session_index.indexer import SessionIndexer
from tests.test_footprint_shape import assistant, prompt, request, result, shape, tool_def, tool_use

SID = "f00d0000-0000-4000-8000-00000000a3a3"
SUBAGENTS = Path(__file__).parent / "fixtures" / "subagents"
SUBAGENT_PROJECT = "-Users-testuser-work-demo-project"
SUBAGENT_SESSION = "5ab0c0de-0000-4000-8000-0000000000a2"


def _write(project_dir: Path, entries: list[dict], sid: str = SID) -> None:
    lines = [json.dumps({"sessionId": sid, "cwd": "/Users/testuser/work/demo-project", **e}) for e in entries]
    (project_dir / f"{sid}.jsonl").write_text("\n".join(lines) + "\n")


def _index(indexer: SessionIndexer, project_dir: Path, entries: list[dict]) -> Path:
    _write(project_dir, entries)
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


def _ctx(n: int) -> dict[str, int]:
    """Usage whose context size is n (all cache-read but one input token)."""
    return {"inp": 1, "read": n - 1}


def _turn_lines(out: str) -> dict[int, list[str]]:
    """The turn table's rows by turn number, split on two or more spaces (so a blank cell is left out)."""
    rows: dict[int, list[str]] = {}
    in_table = False
    for line in out.splitlines():
        if line.lstrip().startswith("Turn "):
            in_table = True
            continue
        if in_table and not line.strip():
            break
        if in_table and line.split()[0].isdigit():
            cells = [c for c in line.strip().split("  ") if c]
            rows[int(cells[0])] = [c.strip() for c in cells]
    return rows


def _segments(out: str) -> list[list[str]]:
    """Each top-pieces section's rows, first column (kind and name) only."""
    sections: list[list[str]] = []
    for line in out.splitlines():
        if line.startswith("Top pieces"):
            sections.append([])
        elif sections and line.startswith("  ") and line.strip():
            sections[-1].append(" ".join(line.split()[:2]))
        elif sections and not line.strip():
            continue
    return sections


def _bash_session() -> list[dict]:
    return [
        prompt("list the logs"),
        assistant("m1", [tool_use("t1", "Bash", {"command": "cat big.log"})], **_ctx(1_000)),
        result("t1", "x" * 200_000),
        assistant("m2", [tool_use("t2", "Read", {"file_path": "a.py"})], **_ctx(81_000)),
        result("t2", "y" * 5_000),
        assistant("m3", **_ctx(83_100)),
    ]


def test_large_tool_result_is_top(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], indexer: SessionIndexer, project_dir: Path
) -> None:
    db = _index(indexer, project_dir, _bash_session())
    code, out, err = _run(monkeypatch, capsys, db, "footprint", SID[:8])
    assert (code, err) == (0, "")
    assert f"({SID})" in out.splitlines()[0]
    (top,) = _segments(out)
    assert top[0] == "tool_result Bash"
    turns = _turn_lines(out)
    assert "tool_result Bash" in turns[2][-1]
    assert "~80,000" in turns[2][-1]  # 200,000 bytes at 2.5


def test_header_and_summary(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], indexer: SessionIndexer, project_dir: Path
) -> None:
    db = _index(indexer, project_dir, _bash_session())
    _, out, _ = _run(monkeypatch, capsys, db, "footprint", SID)
    assert "2.5 bytes per token" in out
    assert "estimate" in out
    assert "Turns: 3 · peak 83,100 · final 83,100 · compactions 0" in out


def test_pieces_count_when_added_note(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], indexer: SessionIndexer, project_dir: Path
) -> None:
    db = _index(indexer, project_dir, _bash_session())
    _, out, _ = _run(monkeypatch, capsys, db, "footprint", SID)
    assert "count once, on the turn they were added" in out


def test_configured_ratio_used(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    indexer: SessionIndexer,
    project_dir: Path,
) -> None:
    db = _index(indexer, project_dir, _bash_session())
    monkeypatch.setattr("session_index.config.get_footprint_bytes_per_token", lambda: 2.0)
    _, out, _ = _run(monkeypatch, capsys, db, "footprint", SID)
    assert "2 bytes per token" in out
    assert "~100,000" in _turn_lines(out)[2][-1]


def test_context_sizes_match_usage(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], indexer: SessionIndexer, projects_root: Path
) -> None:
    shutil.copytree(SUBAGENTS / SUBAGENT_PROJECT, projects_root / SUBAGENT_PROJECT)
    indexer.index_incremental()
    usage = dict(
        indexer.conn.execute(
            "SELECT turn, input_tokens + cache_read_tokens + cache_creation_tokens FROM session_turns"
            " WHERE session_id = ?",
            (SUBAGENT_SESSION,),
        ).fetchall()
    )
    assert usage[1] == 10 + 40 + 5  # the fixture's first assistant usage: input, cache-read, cache-creation
    _, out, _ = _run(monkeypatch, capsys, indexer.db_path, "footprint", SUBAGENT_SESSION, "--all")
    shown = {t: int(cells[2].replace(",", "")) for t, cells in _turn_lines(out).items()}
    assert shown == usage


def test_top_pieces_per_segment(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], indexer: SessionIndexer, project_dir: Path
) -> None:
    entries = [
        prompt("read it"),
        assistant("m1", [tool_use("t1", "Read", {"file_path": "big.py"})], **_ctx(1_000)),
        result("t1", "r" * 100_000),
        assistant("m2", **_ctx(41_000)),
        prompt("This session is being continued from a previous conversation.", isCompactSummary=True),
        assistant("m3", [tool_use("t2", "Bash", {"command": "ls"})], **_ctx(5_000)),
        result("t2", "b" * 50_000),
        assistant("m4", **_ctx(25_000)),
    ]
    db = _index(indexer, project_dir, entries)
    _, out, _ = _run(monkeypatch, capsys, db, "footprint", SID)
    first, second = _segments(out)
    assert first[0] == "tool_result Read"
    assert second[0] == "tool_result Bash"
    assert "tool_result Bash" not in first and "tool_result Read" not in second
    assert "Top pieces, turns 1-2" in out and "Top pieces, turns 3-4" in out
    assert "compactions 1" in out


def test_top_limits_each_segment(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], indexer: SessionIndexer, project_dir: Path
) -> None:
    db = _index(indexer, project_dir, _bash_session())
    _, out, _ = _run(monkeypatch, capsys, db, "footprint", SID, "--top", "1")
    assert _segments(out) == [["tool_result Bash"]]
    code, _, err = _run(monkeypatch, capsys, db, "footprint", SID, "--top", "0")
    assert code == 2 and "--top" in err


def test_default_top_is_ten(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], indexer: SessionIndexer, project_dir: Path
) -> None:
    entries: list[dict] = [prompt("go")]
    for k in range(1, 13):
        entries += [assistant(f"m{k}", [tool_use(f"t{k}", f"Tool{k:02}")], **_ctx(1_000 * k)), result(f"t{k}", "z" * k)]
    entries.append(assistant("m13", **_ctx(20_000)))
    db = _index(indexer, project_dir, entries)
    _, out, _ = _run(monkeypatch, capsys, db, "footprint", SID)
    (top,) = _segments(out)
    assert len(top) == 10


def test_ambiguous_prefix_errors(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], indexer: SessionIndexer, project_dir: Path
) -> None:
    _write(project_dir, _bash_session())
    _write(project_dir, _bash_session(), sid="f00d0000-0000-4000-8000-00000000b4b4")
    indexer.index_incremental()
    code, out, _ = _run(monkeypatch, capsys, indexer.db_path, "footprint", "f00d")
    assert code == 1 and "footprint" not in out


def _growing(n: int, drop_at: int) -> list[dict]:
    """n turns, turn k growing by 1,000·k, except turn drop_at, which drops to 30,000."""
    entries: list[dict] = [prompt("go")]
    size = 0
    for k in range(1, n + 1):
        size = 30_000 if k == drop_at else size + 1_000 * k
        entries.append(assistant(f"m{k}", **_ctx(size)))
        entries.append(prompt(f"next {k}"))
    return entries


def test_compaction_turn_listed(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], indexer: SessionIndexer, project_dir: Path
) -> None:
    db = _index(indexer, project_dir, _growing(30, drop_at=25))
    _, out, _ = _run(monkeypatch, capsys, db, "footprint", SID)
    turns = _turn_lines(out)
    assert 25 in turns and turns[25][3].startswith("-")
    assert (len(turns[25]), len(turns[24])) == (5, 6)  # unexplained growth is blank on a drop
    assert set(turns) == {25, *range(10, 25), *range(26, 31)}  # the 20 largest growths and the drop
    assert list(turns) == sorted(turns)
    assert "9 turns not listed" in out
    _, out, _ = _run(monkeypatch, capsys, db, "footprint", SID, "--all")
    assert set(_turn_lines(out)) == set(range(1, 31))
    assert "not listed" not in out


def test_no_shapes_note(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], indexer: SessionIndexer, project_dir: Path
) -> None:
    db = _index(indexer, project_dir, _bash_session())
    _, out, _ = _run(monkeypatch, capsys, db, "footprint", SID)
    assert "records no request shapes" in out
    assert _turn_lines(out)
    with_shapes = [
        shape("h1", "You are Claude Code.", [tool_def("Bash")]),
        prompt("hi"),
        request("h1"),
        assistant("m1", **_ctx(20_000)),
    ]
    db = _index(indexer, project_dir, with_shapes)
    _, out, _ = _run(monkeypatch, capsys, db, "footprint", SID)
    assert "records no request shapes" not in out


def test_no_turns(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], indexer: SessionIndexer, project_dir: Path
) -> None:
    db = _index(indexer, project_dir, [prompt("hello"), prompt("anyone?")])
    code, out, _ = _run(monkeypatch, capsys, db, "footprint", SID)
    assert code == 0
    assert out.splitlines()[-1] == "No footprint recorded for this session."


@pytest.mark.parametrize("given", [f"{SUBAGENT_SESSION}/a1f0001", "zzzz"], ids=["child-key", "no-match"])
def test_unknown_id_errors(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    indexer: SessionIndexer,
    projects_root: Path,
    given: str,
) -> None:
    shutil.copytree(SUBAGENTS / SUBAGENT_PROJECT, projects_root / SUBAGENT_PROJECT)
    indexer.index_incremental()
    code, out, err = _run(monkeypatch, capsys, indexer.db_path, "footprint", given)
    assert code == 1 and out == ""
    assert "No indexed session matches" in err


def test_session_required(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], indexer: SessionIndexer, project_dir: Path
) -> None:
    db = _index(indexer, project_dir, _bash_session())
    code, _, err = _run(monkeypatch, capsys, db, "footprint")
    assert code == 2 and "footprint" in err


def test_old_schema_reads_as_empty(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], indexer: SessionIndexer, project_dir: Path
) -> None:
    db = _index(indexer, project_dir, _bash_session())
    indexer.close()
    conn = sqlite3.connect(db)
    conn.executescript("DROP TABLE session_turns; DROP TABLE session_footprint; PRAGMA user_version = 17;")
    conn.close()
    code, out, _ = _run(monkeypatch, capsys, db, "footprint", SID)
    assert code == 0
    assert out.splitlines()[-1] == "No footprint recorded for this session."
    conn = sqlite3.connect(db)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 17
        assert not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'session_turns'").fetchone()
    finally:
        conn.close()
    indexer.connect()  # the fixture closes it


def test_footprint_in_script_mode(indexer: SessionIndexer, project_dir: Path, tmp_path: Path) -> None:
    db = _index(indexer, project_dir, _bash_session())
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
        [sys.executable, str(script), "footprint", SID[:8]], capture_output=True, text=True, env=env, cwd=tmp_path
    )
    assert out.returncode == 0, out.stderr
    assert "tool_result Bash" in out.stdout
