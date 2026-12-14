"""S2: `analytics()` breaks down by environment, model, skill and MCP server
(the `<server>` in an `mcp__<server>__<fn>` tool_name), excludes automated
sessions by default, and adds N4's estimated cost only when a price table is
given. `format_analytics()` renders the new sections."""

import json
import sys

import pytest

from session_index import cli
from session_index.analyzer import analytics, format_analytics
from session_index.indexer import SessionIndexer

SONNET = "claude-sonnet-5-20261001"
OPUS = "claude-opus-5-5"
PRICES = {"claude-sonnet-5": {"input": 3.0, "output": 15.0, "cache_write": 3.75, "cache_read": 0.30}}


def _write_session(project_dir, session_id, model, tools, cwd="/Users/testuser/work/demo-project"):
    """A two-turn (non-automated) session whose one assistant reply uses
    `model` and calls each tool in `tools` (a list of (name, input) pairs)."""
    base = {"cwd": cwd, "sessionId": session_id, "version": "2.1.100", "gitBranch": "main", "entrypoint": "cli"}
    usage = {
        "input_tokens": 1000,
        "output_tokens": 2000,
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": 0,
    }
    tool_blocks = [
        {"type": "tool_use", "id": f"t{i}", "name": name, "input": inp} for i, (name, inp) in enumerate(tools)
    ]
    entries = [
        {**base, "type": "user", "timestamp": "2026-04-02T10:00:00.000Z", "uuid": "u1",
         "message": {"role": "user", "content": "First question."}},
        {**base, "type": "assistant", "timestamp": "2026-04-02T10:00:01.000Z", "uuid": "a1",
         "message": {"id": f"msg_{session_id}", "role": "assistant", "model": model,
                     "content": [{"type": "text", "text": "ok"}, *tool_blocks], "usage": usage}},
        {**base, "type": "user", "timestamp": "2026-04-02T10:01:00.000Z", "uuid": "u2",
         "message": {"role": "user", "content": "Second question."}},
    ]  # fmt: skip
    path = project_dir / f"{session_id}.jsonl"
    path.write_text("\n".join(json.dumps(e) for e in entries) + "\n")
    return path


@pytest.fixture
def two_env_indexer(tmp_path):
    """An indexer over two projects_dirs (two environments), plus one project
    folder in each."""
    roots = [tmp_path / ".claude-personal" / "projects", tmp_path / ".claude-work" / "projects"]
    dirs = []
    for root in roots:
        d = root / "-Users-testuser-work-demo-project"
        d.mkdir(parents=True)
        dirs.append(d)
    idx = SessionIndexer(db_path=tmp_path / "sessions.db", projects_dirs=roots)
    idx.connect()
    yield idx, dirs
    idx.close()


@pytest.fixture
def populated(two_env_indexer):
    idx, (personal, work) = two_env_indexer
    tools_a = [
        ("mcp__basic-memory__bm_search", {"query": "x"}),
        ("mcp__basic-memory__bm_read", {"identifier": "y"}),
        ("mcp__plugin_browser-tools_playwright__browser_click", {}),
        ("Read", {"file_path": "/tmp/a"}),
        ("Skill", {"skill": "save-session"}),
    ]
    tools_b = [("mcp__basic-memory__bm_search", {"query": "z"}), ("Bash", {"command": "ls"})]
    idx.index_session(file_path=str(_write_session(personal, "sess-a", SONNET, tools_a)))
    idx.index_session(file_path=str(_write_session(work, "sess-b", OPUS, tools_b)))
    # Automated (scratch cwd under /tmp): must not show up by default.
    tools_c = [("mcp__freshbooks__create_time_entry", {}), ("Skill", {"skill": "scratch-skill"})]
    idx.index_session(file_path=str(_write_session(work, "sess-c", OPUS, tools_c, cwd="/tmp/scratch")))
    return idx, personal, work


def test_breaks_down_by_environment(populated):
    idx, personal, work = populated
    rows = {r["env"]: r for r in analytics(db_path=idx.db_path)["by_env"]}
    assert set(rows) == {str(personal.parent), str(work.parent)}
    assert rows[str(personal.parent)]["sessions"] == 1
    assert rows[str(work.parent)]["sessions"] == 1


def test_breaks_down_by_model(populated):
    idx, _, _ = populated
    rows = {r["model"]: r for r in analytics(db_path=idx.db_path)["by_model"]}
    assert set(rows) == {SONNET, OPUS}
    assert rows[SONNET]["sessions"] == 1
    assert rows[SONNET]["total_tokens"] == 3000


def test_breaks_down_by_skill(populated):
    idx, _, _ = populated
    rows = analytics(db_path=idx.db_path)["by_skill"]
    assert [(r["skill_name"], r["sessions"]) for r in rows] == [("save-session", 1)]


def test_breaks_down_by_mcp_server_parsed_from_tool_name(populated):
    """The server is everything between `mcp__` and the next `__`, so a
    plugin server's own single underscores/hyphens survive. Non-MCP tools
    (Read, Bash, Skill) are left out of this breakdown."""
    idx, _, _ = populated
    rows = {r["server"]: r for r in analytics(db_path=idx.db_path)["by_mcp_server"]}
    assert set(rows) == {"basic-memory", "plugin_browser-tools_playwright"}
    assert rows["basic-memory"]["calls"] == 3
    assert rows["basic-memory"]["tools"] == 2
    assert rows["basic-memory"]["sessions"] == 2


def test_breakdowns_include_automated_sessions_only_on_request(populated):
    idx, _, _ = populated
    result = analytics(db_path=idx.db_path, include_automated=True)
    assert "freshbooks" in {r["server"] for r in result["by_mcp_server"]}
    assert "scratch-skill" in {r["skill_name"] for r in result["by_skill"]}
    assert {r["model"]: r["sessions"] for r in result["by_model"]}[OPUS] == 2


def test_no_cost_without_price_table(populated):
    idx, _, _ = populated
    result = analytics(db_path=idx.db_path)
    assert "estimated_cost" not in result
    assert all("estimated_cost" not in r for r in result["by_model"] + result["by_env"])
    assert "est_cost" not in format_analytics(result)


def test_cost_with_price_table_reuses_n4_pricing(populated):
    idx, personal, work = populated
    result = analytics(db_path=idx.db_path, price_table=PRICES)
    sonnet_cost = (1000 * 3.0 + 2000 * 15.0) / 1_000_000
    by_model = {r["model"]: r for r in result["by_model"]}
    assert by_model[SONNET]["estimated_cost"] == pytest.approx(sonnet_cost)
    assert by_model[OPUS]["estimated_cost"] is None
    assert by_model[OPUS]["unpriced_models"] == [OPUS]
    by_env = {r["env"]: r for r in result["by_env"]}
    assert by_env[str(personal.parent)]["estimated_cost"] == pytest.approx(sonnet_cost)
    assert by_env[str(work.parent)]["estimated_cost"] is None
    assert result["estimated_cost"] == pytest.approx(sonnet_cost)
    assert result["unpriced_models"] == [OPUS]


def test_format_analytics_shows_breakdowns_and_cost_column(populated):
    idx, _, _ = populated
    plain = format_analytics(analytics(db_path=idx.db_path))
    for heading in ("By environment", "By model", "By skill", "By MCP server"):
        assert heading in plain
    assert "env:personal" in plain
    assert "basic-memory" in plain

    priced = format_analytics(analytics(db_path=idx.db_path, price_table=PRICES))
    assert "est_cost" in priced
    assert "$0.0330" in priced
    assert "n/a*" in priced


@pytest.mark.parametrize("prices, expect_cost", [({}, False), (PRICES, True)])
def test_cli_analytics_cost_column_follows_config_price_table(populated, monkeypatch, capsys, prices, expect_cost):
    idx, _, _ = populated
    monkeypatch.setattr(cli.config, "get_price_table", lambda: prices)
    monkeypatch.setattr(sys, "argv", ["sessions", "--db-path", str(idx.db_path), "analytics"])
    cli.main()
    out = capsys.readouterr().out
    assert "By MCP server" in out
    assert ("est_cost" in out) is expect_cost
    assert ("Estimated cost" in out) is expect_cost
