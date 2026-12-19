"""N9: memory-workflow overhead report (`sessions report memory`)."""

import json
import sys
from datetime import datetime, timedelta, timezone

from session_index import cli
from session_index.records import MemoryUse
from session_index.search import SessionSearch

BM = "mcp__basic-memory__bm_search"
BM_WRITE = "mcp__basic-memory__bm_write"
OMC_MEMORY = "mcp__plugin_oh-my-claudecode_t__project_memory_read"


def _ts(when: datetime, minutes: int) -> str:
    return (when + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def write_session(project_dir, session_id: str, tool_names: list[str], when: datetime, cwd: str = "/work/demo"):
    """A two-prompt session at `when` calling `tool_names` in order."""
    entries = [
        {"type": "user", "timestamp": _ts(when, 0), "cwd": cwd, "message": {"content": "First real prompt here"}},
        {"type": "user", "timestamp": _ts(when, 1), "cwd": cwd, "message": {"content": "Second real prompt here"}},
    ]
    for i, name in enumerate(tool_names):
        tool_input = {"Agent": {"subagent_type": "Explore"}, "Skill": {"skill": "demo-skill"}}.get(name, {})
        entries.append(
            {
                "type": "assistant",
                "timestamp": _ts(when, i + 2),
                "cwd": cwd,
                "message": {
                    "id": f"m{i}",
                    "content": [{"type": "tool_use", "id": f"t{i}", "name": name, "input": tool_input}],
                },
            }
        )
    path = project_dir / f"{session_id}.jsonl"
    path.write_text("".join(json.dumps(e) + "\n" for e in entries))
    return path


NOW = datetime.now(timezone.utc)
RECENT = NOW - timedelta(days=2)
OLD = NOW - timedelta(days=60)


def index(indexer, project_dir, session_id, tools, when=RECENT, **kwargs):
    indexer.index_session(file_path=str(write_session(project_dir, session_id, tools, when, **kwargs)))


def report(indexer, **kwargs) -> dict[str, MemoryUse]:
    searcher = SessionSearch(db_path=indexer.db_path)
    searcher.connect()
    try:
        return {r.session_id: r for r in searcher.memory_report(**kwargs)}
    finally:
        searcher.close()


def test_counts_memory_calls_and_total_tool_calls(indexer, project_dir):
    index(indexer, project_dir, "mixed", ["Read", BM, "Grep", BM_WRITE])
    row = report(indexer)["mixed"]
    assert row.tool_calls == 4
    assert row.memory_calls == 2


def test_only_basic_memory_tools_match_not_other_memory_tools(indexer, project_dir):
    index(indexer, project_dir, "omc", ["Read", OMC_MEMORY])
    assert report(indexer)["omc"].memory_calls == 0


def test_agent_and_skill_calls_are_not_tool_calls(indexer, project_dir):
    # Agent/Skill are their own event kinds, so they're neither in the total nor the window.
    index(indexer, project_dir, "delegating", ["Agent", "Skill", "Read", BM])
    row = report(indexer, within=2)["delegating"]
    assert row.tool_calls == 2
    assert row.memory_first_k == 1


def test_first_k_vs_later_classification(indexer, project_dir):
    index(indexer, project_dir, "split", [BM, "Read", "Grep", BM, BM])
    row = report(indexer, within=2)["split"]
    assert row.memory_calls == 3
    assert row.memory_first_k == 1
    assert report(indexer, within=4)["split"].memory_first_k == 2


def test_sessions_outside_the_window_are_excluded(indexer, project_dir):
    index(indexer, project_dir, "recent", [BM])
    index(indexer, project_dir, "old", [BM], when=OLD)
    since = (NOW - timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%S")
    assert set(report(indexer, since=since)) == {"recent"}
    assert set(report(indexer)) == {"recent", "old"}


def test_automated_sessions_excluded_by_default(indexer, project_dir):
    index(indexer, project_dir, "real", [BM])
    index(indexer, project_dir, "scratch", [BM], cwd="/tmp/scratch")
    assert set(report(indexer)) == {"real"}
    assert set(report(indexer, include_automated=True)) == {"real", "scratch"}


def test_report_memory_cli(indexer, project_dir, monkeypatch, capsys):
    index(indexer, project_dir, "uses-memory", [BM, "Read", "Grep", BM])
    index(indexer, project_dir, "no-memory", ["Read", "Grep"])
    index(indexer, project_dir, "old", [BM], when=OLD)
    argv = ["sessions", "--db-path", str(indexer.db_path), "report", "memory", "--days", "30", "--within", "2"]
    monkeypatch.setattr(sys, "argv", argv)
    cli.main()
    out = capsys.readouterr().out
    assert "1 of 2 sessions used basic-memory" in out
    assert "2 of 6 tool calls (33.3%)" in out
    assert "1 within the first 2 tool calls" in out
    assert "uses-mem" in out
    assert "no-memor" not in out
    assert "old" not in out
