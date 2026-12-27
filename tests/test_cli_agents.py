"""`sessions agents <session>` (A2 D9): a session's subagents as a tree. The fixture set is tests/fixtures/subagents/
(its README lists each child)."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from session_index import agents_cli, cli, cli_usage, records
from session_index.indexer import SessionIndexer
from session_index.records import ChildRow
from session_index.search import SessionSearch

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


# --- --agents (D7): child totals added to their session's ---------------------------------------------------------

PAIR = "5010c0de-0000-4000-8000-0000000000b5"
MODEL = "claude-sonnet-5-20261001"
CWD = "/Users/testuser/work/pair-project"


def _entry(kind: str, ts: str, content: object, agent: str | None = None, **message: object) -> dict[str, object]:
    entry: dict[str, object] = {
        "type": kind,
        "sessionId": PAIR,
        "cwd": CWD,
        "version": "2.1.120",
        "gitBranch": "main",
        "timestamp": f"2026-11-03T10:{ts}.000Z",
        "uuid": f"u-{agent}-{ts}",
        "message": {"role": kind, "content": content, **message},
    }
    if agent:
        entry |= {"isSidechain": True, "agentId": agent}
    return entry


def _calls(agent: str | None, start: int, calls: list[tuple[str, str, bool, int]]) -> list[dict[str, object]]:
    """An assistant tool call and its result per (tool, path, is_error, output_tokens), a minute apart."""
    out: list[dict[str, object]] = []
    for i, (tool, path, failed, output) in enumerate(calls):
        use = {"type": "tool_use", "id": f"t-{agent}-{i}", "name": tool, "input": {"file_path": path}}
        if tool == "Edit":
            use["input"] |= {"old_string": "a", "new_string": "b"}  # type: ignore[operator]
        usage = {"input_tokens": 0, "output_tokens": output, "cache_creation_input_tokens": 0,
                 "cache_read_input_tokens": 0}  # fmt: skip
        out.append(
            _entry("assistant", f"{start + i:02d}:00", [use], agent, model=MODEL, usage=usage, id=f"m{agent}{i}")
        )
        result = {"type": "tool_result", "tool_use_id": f"t-{agent}-{i}", "content": "ok", "is_error": failed}
        out.append(_entry("user", f"{start + i:02d}:30", [result], agent))
    return out


def _write(path: Path, entries: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(e) + "\n" for e in entries))


@pytest.fixture
def pair(indexer: SessionIndexer, projects_root: Path) -> Path:
    """A session that reads README.md once (100 output tokens), and its child, which reads util.py three times (one
    of them fails) and edits src/app.py (50 output tokens in all)."""
    project = projects_root / "-Users-testuser-work-pair-project"
    _write(
        project / f"{PAIR}.jsonl",
        [
            _entry("user", "00:00", "Tidy the app."),
            *_calls(None, 1, [("Read", f"{CWD}/README.md", False, 100)]),
            _entry("user", "05:00", "And the tests."),
        ],
    )
    reads = [("Read", f"{CWD}/src/util.py", i == 1, 10) for i in range(3)]
    _write(
        project / PAIR / "subagents" / "agent-ab0001.jsonl",
        [
            _entry("user", "02:00", "Edit the app.", "ab0001"),
            *_calls("ab0001", 3, [*reads, ("Edit", f"{CWD}/src/app.py", False, 20)]),
        ],
    )
    indexer.index_incremental()
    return indexer.db_path


def _counts(out: str, name: str) -> str:
    (line,) = [ln for ln in out.splitlines() if ln.strip().startswith(name)]
    return " ".join(line.split())


def test_tools_agents_flag(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], pair: Path) -> None:
    _, out, _ = _run(monkeypatch, capsys, pair, "tools")
    assert _counts(out, "Read") == "Read 1 uses (1 sessions)"
    assert "Edit" not in out
    _, out, _ = _run(monkeypatch, capsys, pair, "tools", "--agents")
    assert _counts(out, "Read") == "Read 4 uses (1 sessions)"
    assert _counts(out, "Edit") == "Edit 1 uses (1 sessions)"
    # One session line, its own and its child's calls summed.
    _, out, _ = _run(monkeypatch, capsys, pair, "tools", "Read", "--agents")
    assert [ln.split(" · ")[1].split()[0] for ln in out.splitlines() if "◆" in ln] == ["Read"]
    assert f"◆ {PAIR[:8]} · Read ×4" in out
    _, out, _ = _run(monkeypatch, capsys, pair, "tools", "Edit")
    assert "◆" not in out


def test_skills_agents_flag(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], db: Path) -> None:
    # child-only-skill is called by a2f0002 only.
    _, out, _ = _run(monkeypatch, capsys, db, "skills")
    assert "child-only-skill" not in out and "review" in out
    _, out, _ = _run(monkeypatch, capsys, db, "skills", "--agents")
    assert _counts(out, "child-only-skill") == "child-only-skill (tool ) 1 uses (1 sessions)"
    _, out, _ = _run(monkeypatch, capsys, db, "skills", "child-only", "--agents")
    assert f"◆ {SESSION[:8]} · child-only-skill (tool) ×1" in out
    _, out, _ = _run(monkeypatch, capsys, db, "skills", "child-only")
    assert "◆" not in out


def test_files_agents_flag(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], pair: Path) -> None:
    _, out, _ = _run(monkeypatch, capsys, pair, "files", "app.py")
    assert out.strip() == "No matching files."
    _, out, _ = _run(monkeypatch, capsys, pair, "files", "app.py", "--agents")
    assert f"◆ {PAIR[:8]} · 2026-11-03 · Edit ×1  {CWD}/src/app.py" in out
    _, out, _ = _run(monkeypatch, capsys, pair, "files", "--session", PAIR[:8])
    assert [ln.split() for ln in out.splitlines() if "×" in ln] == [["Read", "×1", f"{CWD}/README.md"]]
    _, out, _ = _run(monkeypatch, capsys, pair, "files", "--session", PAIR[:8], "--agents")
    assert sorted(ln.split()[2] for ln in out.splitlines() if "×" in ln) == [
        f"{CWD}/README.md",
        f"{CWD}/src/app.py",
        f"{CWD}/src/util.py",
    ]
    assert ["Read", "×3", f"{CWD}/src/util.py"] in [ln.split() for ln in out.splitlines()]


def test_files_agents_merge_touches_of_one_file(indexer: SessionIndexer, db: Path) -> None:
    # a1f0001 reads parsing.py three times and a3f0003 once: one row for the session, counts summed, the times
    # spanning both. a3f0003's first read is moved earlier, so the earliest first time is a different row's than the
    # latest.
    indexer.conn.execute(
        "UPDATE session_files SET first_ts = '2026-11-02T09:00:00.000Z' WHERE session_id = ?", (f"{SESSION}/a3f0003",)
    )
    indexer.conn.commit()
    searcher = _searcher(db)
    try:
        (row,) = [r for r in searcher.files_in_session(SESSION) if r.path.endswith("parsing.py")]
        (match,) = searcher.sessions_touching_path("parsing.py")
    finally:
        searcher.close()
    times = indexer.conn.execute(
        "SELECT MIN(first_ts), MAX(last_ts) FROM session_files WHERE path LIKE '%parsing.py'"
    ).fetchone()
    assert (row.session_id, row.op, row.count, row.first_ts, row.last_ts) == (SESSION, "Read", 4, *times)
    assert (match.session_id, match.count, match.last_ts) == (SESSION, 4, times[1])


def test_find_file_agents_flag(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], pair: Path) -> None:
    _, out, _ = _run(monkeypatch, capsys, pair, "find", "--file", "app.py")
    assert out.strip() == "No sessions match those filters."
    _, out, _ = _run(monkeypatch, capsys, pair, "find", "--file", "app.py", "--agents")
    assert "1 sessions" in out and PAIR[:8] in out
    # The session's own touches still match with --agents.
    _, out, _ = _run(monkeypatch, capsys, pair, "find", "--file", "README.md", "--agents")
    assert "1 sessions" in out and PAIR[:8] in out


def _cost(searcher: SessionSearch, **kw: object) -> list[tuple[object, ...]]:
    return [
        (r.row.label, r.row.output_tokens, r.row.session_count, r.estimated_cost)
        for r in searcher.cost(**kw)  # type: ignore[arg-type]
    ]


def _searcher(db: Path, *, agents: bool = True) -> SessionSearch:
    searcher = SessionSearch(db_path=db, agents=agents)
    searcher.connect()
    return searcher


def test_cost_agents_flag(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], pair: Path) -> None:
    monkeypatch.setattr(cli_usage.config, "get_price_table", dict)
    _, out, _ = _run(monkeypatch, capsys, pair, "cost")
    assert _counts(out, MODEL).split()[2:] == ["100", "0", "0", "-", "1"]
    _, out, _ = _run(monkeypatch, capsys, pair, "cost", "--agents", "--by", "project")
    assert _counts(out, "pair project").split()[3:] == ["150", "0", "0", "-", "1"]


def test_cost_agents_prices_children(pair: Path) -> None:
    prices = {"claude-sonnet-5": {"output": 10.0}}
    own, agents = _searcher(pair, agents=False), _searcher(pair)
    try:
        assert _cost(own, price_table=prices) == [(MODEL, 100, 1, pytest.approx(0.001))]
        assert _cost(agents, price_table=prices) == [(MODEL, 150, 1, pytest.approx(0.0015))]
        day = records.CostGrouping.DAY
        assert _cost(agents, price_table=prices, by=day) == [("2026-11-03", 150, 1, pytest.approx(0.0015))]
    finally:
        own.close()
        agents.close()


def test_friction_agents_flag(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], pair: Path) -> None:
    _, out, _ = _run(monkeypatch, capsys, pair, "friction")
    assert _counts(out, "pair project").split()[2:] == ["1", "0", "0", "0", "0"]
    _, out, _ = _run(monkeypatch, capsys, pair, "friction", "--agents")
    assert _counts(out, "pair project").split()[2:] == ["1", "0", "1", "0", "0"]


def test_friction_agents_flag_keeps_the_sessions_own_signals(pair: Path, indexer: SessionIndexer) -> None:
    # Signals only the session had (its children clean) still count with --agents.
    indexer.conn.execute(
        "UPDATE sessions SET interrupts = 1, tool_errors = 1, ask_user_questions = 1 WHERE session_id = ?", (PAIR,)
    )
    indexer.conn.execute("UPDATE session_subagents SET interrupts = 0, tool_errors = 0, ask_user_questions = 0")
    indexer.conn.commit()
    searcher = _searcher(pair)
    try:
        assert [(r.interrupted, r.tool_errored, r.asked_user) for r in searcher.friction()] == [(1, 1, 1)]
    finally:
        searcher.close()


def test_friction_agents_flag_counts_only_its_own_children(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], pair: Path, indexer: SessionIndexer
) -> None:
    # A second session in the project, with no children: the first one's child's error isn't its signal.
    (source,) = indexer.projects_dirs[0].glob(f"*/{PAIR}.jsonl")
    other = PAIR.replace("b5", "b6")
    (source.parent / f"{other}.jsonl").write_text(source.read_text().replace(PAIR, other))
    indexer.index_incremental()
    _, out, _ = _run(monkeypatch, capsys, pair, "friction", "--agents")
    assert _counts(out, "pair project").split()[2:] == ["2", "0", "1", "0", "0"]


def test_agents_flag_filters_by_the_session(pair: Path, indexer: SessionIndexer) -> None:
    # Periods and the automated filter are the session's: mark it automated and its child's rows go with it.
    indexer.conn.execute("UPDATE sessions SET is_automated = 1 WHERE session_id = ?", (PAIR,))
    indexer.conn.commit()
    searcher = _searcher(pair)
    try:
        assert searcher.cost() == []
        assert _cost(searcher, include_automated=True) == [(MODEL, 150, 1, None)]
        assert [r.tool_errored for r in searcher.friction(include_automated=True)] == [1]
        assert searcher.friction() == []
        assert searcher.sessions_touching_path("app.py") == []
        assert [m.path for m in searcher.sessions_touching_path("app.py", include_automated=True)] == [
            f"{CWD}/src/app.py"
        ]
    finally:
        searcher.close()


def test_agents_flag_drops_orphan_rows(pair: Path, indexer: SessionIndexer) -> None:
    # A child key with no session_subagents row is no one's: --agents can't attribute it, so it is left out.
    indexer.conn.execute("DELETE FROM session_subagents")
    indexer.conn.commit()
    own, agents = _searcher(pair, agents=False), _searcher(pair)
    try:
        assert {t.tool_name: t.total for t in agents.top_tools()} == {"Read": 1}
        assert _cost(agents) == [(MODEL, 100, 1, None)]
        assert agents.files_in_session(PAIR) == own.files_in_session(PAIR)
        assert agents.find(file="app.py") == []
        assert [r.tool_errored for r in agents.friction()] == [0]
    finally:
        own.close()
        agents.close()


def test_agents_flag_on_a_db_before_step_17(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], pair: Path, indexer: SessionIndexer
) -> None:
    # Read paths never migrate: with no session_subagents, --agents reads sessions' own rows.
    indexer.conn.execute("DROP TABLE session_subagents")
    indexer.conn.execute("PRAGMA user_version = 16")
    indexer.conn.commit()
    for command in (["tools"], ["skills"], ["files", "app.py"], ["find", "--file", "README"], ["cost"], ["friction"]):
        assert (
            _run(monkeypatch, capsys, pair, *command, "--agents")[1:] == _run(monkeypatch, capsys, pair, *command)[1:]
        )
    assert indexer.conn.execute("PRAGMA user_version").fetchone()[0] == 16
