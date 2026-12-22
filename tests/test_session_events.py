"""N7: the ordered per-session event log (`session_events`) and the
`sessions audit first-tool` query built on it."""

import json
import sys

from session_index import cli, transcript_scan
from session_index.parsing import scan_transcript
from session_index.records import Event
from session_index.search import SessionSearch
from tests.conftest import copy_fixture, fixture_path, read_entries

IDLE_GAP_MINUTES = 15


def events_of(name: str) -> tuple[Event, ...]:
    return scan_transcript(read_entries(fixture_path(name)), IDLE_GAP_MINUTES).events


def by_kind(events: tuple[Event, ...], kind: str) -> list[Event]:
    return [e for e in events if e.kind == kind]


def labelled(entries: list[dict[str, object]]) -> tuple[Event, ...]:
    """The stored event log: the scan's, with blocked and denied results relabelled (A4 D2)."""
    return transcript_scan.scan(entries, (), "t")[1].events


# -- extraction, one test per kind ---------------------------------------------


def test_real_user_prompt_is_a_user_event():
    [event] = by_kind(events_of("events-session"), "user")
    assert event.name is None
    assert event.detail == "Please fix the login redirect bug in the demo app."
    assert event.ts == "2026-07-01T09:01:00.000Z"


def test_slash_command_is_a_slash_event_named_by_command():
    [event] = by_kind(events_of("events-session"), "slash")
    assert event.name == "/review"
    assert event.detail == "login flow"


def test_plain_tool_use_is_a_tool_event_with_short_detail():
    tools = by_kind(events_of("events-session"), "tool")
    assert [e.name for e in tools] == ["Read", "mcp__basic-memory__bm_search", "Edit"]
    assert tools[0].detail == "/Users/testuser/work/demo-project/login.py"
    assert tools[1].detail == "login redirect"


def test_agent_tool_use_is_an_agent_event_named_by_subagent_type():
    [event] = by_kind(events_of("events-session"), "agent")
    assert event.name == "Explore"
    assert event.detail == "Locate login code"


def test_skill_tool_use_is_a_skill_event_named_by_skill():
    [event] = by_kind(events_of("events-session"), "skill")
    assert event.name == "save-session"
    assert event.detail == "midpoint"


def test_interrupt_marker_is_an_interrupt_event():
    [event] = by_kind(events_of("events-session"), "interrupt")
    assert event.detail == "[Request interrupted by user]"


def test_compact_boundary_is_a_compact_event_named_by_trigger():
    [event] = by_kind(events_of("events-session"), "compact")
    assert event.name == "manual"


def test_legacy_summary_entry_is_a_compact_event():
    assert by_kind(events_of("legacy-summary-session"), "compact")


def test_failed_tool_result_and_api_error_are_error_events():
    errors = by_kind(events_of("events-session"), "error")
    assert [(e.name, e.detail) for e in errors] == [
        ("Read", "File does not exist."),
        ("api_error", "overloaded"),
    ]


def test_noise_successful_tool_results_and_compaction_summaries_emit_nothing():
    # 17 entries in the fixture; only 11 of them are events.
    assert len(events_of("events-session")) == 11


def test_detail_is_capped():
    entries = [{"type": "user", "timestamp": "t", "message": {"role": "user", "content": "x" * 500}}]
    [event] = scan_transcript(entries, IDLE_GAP_MINUTES).events
    assert len(event.detail) == 100


# -- ordering ----------------------------------------------------------------------


def test_events_are_in_transcript_order_with_strictly_increasing_seq():
    events = events_of("events-session")
    assert [e.seq for e in events] == list(range(len(events)))
    assert [e.kind for e in events] == [
        "user",
        "slash",
        "tool",
        "error",
        "agent",
        "skill",
        "interrupt",
        "compact",
        "tool",
        "tool",
        "error",
    ]


def test_seq_orders_events_that_share_a_timestamp():
    same_ts = "2026-07-01T10:00:00.000Z"
    entries = [
        {
            "type": "assistant",
            "timestamp": same_ts,
            "message": {
                "id": "m1",
                "content": [
                    {"type": "tool_use", "id": "a", "name": "Grep", "input": {"pattern": "x"}},
                    {"type": "tool_use", "id": "b", "name": "Glob", "input": {"pattern": "y"}},
                ],
            },
        }
    ]
    events = scan_transcript(entries, IDLE_GAP_MINUTES).events
    assert [(e.seq, e.name) for e in events] == [(0, "Grep"), (1, "Glob")]


# -- persistence: snapshot lifecycle ---------------------------------------------


def stored_events(indexer, session_id: str) -> list[tuple]:
    return [
        tuple(r)
        for r in indexer.conn.execute(
            "SELECT seq, kind, name FROM session_events WHERE session_id=? ORDER BY seq", (session_id,)
        )
    ]


def test_events_are_written_on_index(indexer, project_dir):
    path = copy_fixture("events-session", project_dir)
    assert indexer.index_session(file_path=str(path)) is True
    rows = stored_events(indexer, "events-session")
    assert len(rows) == 11
    assert rows[2] == (2, "tool", "Read")


def test_reindex_replaces_events_rather_than_appending(indexer, project_dir):
    path = copy_fixture("events-session", project_dir)
    indexer.index_session(file_path=str(path))
    before = stored_events(indexer, "events-session")
    indexer.conn.execute(
        "INSERT INTO session_events (session_id, seq, ts, kind, name) VALUES ('events-session', 999, NULL, 'tool', 'Stale')"
    )
    indexer.conn.commit()

    indexer.index_session(file_path=str(path))

    assert stored_events(indexer, "events-session") == before


def test_reindex_reflects_a_changed_transcript(indexer, project_dir):
    path = copy_fixture("events-session", project_dir)
    indexer.index_session(file_path=str(path))
    with open(path, "a") as f:
        f.write(
            json.dumps({"type": "user", "timestamp": "2026-07-01T11:00:00.000Z", "message": {"content": "one more"}})
        )
        f.write("\n")

    indexer.index_session(file_path=str(path))

    rows = stored_events(indexer, "events-session")
    assert len(rows) == 12
    assert rows[-1] == (11, "user", None)


# -- sessions audit first-tool ---------------------------------------------------


def write_session(project_dir, session_id: str, tool_names: list[str]):
    """A small non-automated session (two real prompts) calling `tool_names` in order."""
    entries = [
        {"type": "user", "timestamp": "2026-07-02T09:00:00.000Z", "message": {"content": "First real prompt here"}},
        {"type": "user", "timestamp": "2026-07-02T09:01:00.000Z", "message": {"content": "Second real prompt here"}},
    ]
    for i, name in enumerate(tool_names):
        tool_input = {
            "Edit": {"file_path": "/work/demo.py"},
            "Write": {"file_path": "/work/demo.py"},
            "Agent": {"subagent_type": "Explore"},
            "Skill": {"skill": "demo-skill"},
        }.get(name, {})
        entries.append(
            {
                "type": "assistant",
                "timestamp": f"2026-07-02T09:{i + 2:02d}:00.000Z",
                "message": {
                    "id": f"m{i}",
                    "content": [{"type": "tool_use", "id": f"t{i}", "name": name, "input": tool_input}],
                },
            }
        )
    path = project_dir / f"{session_id}.jsonl"
    path.write_text("".join(json.dumps(e) + "\n" for e in entries))
    return path


BM = "mcp__basic-memory__bm_search"


def audit(indexer, **kwargs) -> set[str]:
    searcher = SessionSearch(db_path=indexer.db_path)
    searcher.connect()
    try:
        return {r.session_id for r in searcher.first_tool_audit("basic-memory", **kwargs)}
    finally:
        searcher.close()


def index_all(indexer, project_dir, sessions: dict[str, list[str]]) -> None:
    for sid, tools in sessions.items():
        indexer.index_session(file_path=str(write_session(project_dir, sid, tools)))


def test_audit_lists_sessions_without_a_match_in_the_first_n_tool_calls(indexer, project_dir):
    index_all(
        indexer,
        project_dir,
        {
            "late": ["Read", "Grep", BM],
            "early": [BM, "Read"],
            "never": ["Read", "Edit"],
            "no-tools": [],
        },
    )
    assert audit(indexer, within=2) == {"late", "never"}
    assert audit(indexer, within=3) == {"never"}


def test_audit_counts_only_kind_tool_rows(indexer, project_dir):
    # Agent/Skill calls are their own event kinds, so they don't use up the window.
    index_all(indexer, project_dir, {"delegating": ["Agent", "Skill", "Read", BM]})
    assert audit(indexer, within=2) == set()
    assert audit(indexer, within=1) == {"delegating"}


def test_audit_before_edit_only_counts_calls_before_the_first_edit(indexer, project_dir):
    index_all(
        indexer,
        project_dir,
        {
            "edit-first": ["Edit", BM],
            "checked-first": [BM, "Edit"],
            "no-edit": ["Read"],
            "never": ["Read", "Write"],
        },
    )
    assert audit(indexer, within=10, before_edit=True) == {"edit-first", "never"}
    assert audit(indexer, within=10) == {"no-edit", "never"}


def test_audit_cli(indexer, project_dir, monkeypatch, capsys):
    index_all(indexer, project_dir, {"late": ["Read", "Grep", BM], "early": [BM]})
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "sessions",
            "--db-path",
            str(indexer.db_path),
            "audit",
            "first-tool",
            "--match",
            "basic-memory",
            "--within",
            "2",
        ],
    )
    cli.main()
    out = capsys.readouterr().out
    assert "1 sessions without 'basic-memory' in their first 2 tool calls" in out
    assert "◆ late" in out
    assert "early" not in out


# -- hook blocks and denials (A4 D2) -------------------------------------------


def test_hook_blocked_result_is_a_hook_block_event() -> None:
    entries = read_entries(fixture_path("hooks-session"))
    [event] = by_kind(labelled(entries), "hook_block")
    assert event.name == "PreToolUse:Bash"
    assert event.detail == 'PreToolUse:Bash hook error: [bash "json-guard.sh"]: BLOCKED: use the Edit tool'
    [error] = by_kind(labelled(entries), "error")
    assert (error.name, error.detail) == ("Bash", "Exit code 1\n1 failed")


def test_denied_result_is_a_denied_event() -> None:
    [event] = by_kind(labelled(read_entries(fixture_path("hooks-session"))), "denied")
    assert event.name == "Edit"
    assert event.detail is not None
    assert event.detail.startswith("Permission for this action was denied by the Claude Code auto mode")


def test_user_rejection_is_a_denied_event() -> None:
    edit: dict[str, object] = {"type": "tool_use", "id": "t1", "name": "Edit", "input": {}}
    failed: dict[str, object] = {"type": "tool_result", "tool_use_id": "t1", "is_error": True, "content": "no"}
    decision = {"permissionDecision": {"decision": "reject", "source": "user_reject"}}
    events = labelled([{"type": "assistant", "message": {"content": [edit]}}, _user([failed]) | decision])
    assert [(e.kind.value, e.name, e.detail) for e in events[1:]] == [("denied", "Edit", "no")]


def test_only_kind_and_name_change() -> None:
    entries = read_entries(fixture_path("hooks-session"))
    before = scan_transcript(entries, IDLE_GAP_MINUTES).events
    after = labelled(entries)
    assert [(e.seq, e.ts, e.detail) for e in after] == [(e.seq, e.ts, e.detail) for e in before]
    changed = [(b.kind.value, a.kind.value) for b, a in zip(before, after, strict=True) if a != b]
    assert changed == [("error", "hook_block"), ("error", "denied")]


def _user(content: list[dict[str, object]]) -> dict[str, object]:
    return {"type": "user", "timestamp": "2026-12-01T09:00:00Z", "message": {"role": "user", "content": content}}


def _blocking(name: str, tid: str) -> dict[str, object]:
    error = {"blockingError": "no", "command": "x.sh"}
    body = {"type": "hook_blocking_error", "hookName": name, "hookEvent": name.split(":")[0], "toolUseID": tid}
    return {"type": "attachment", "attachment": {**body, "blockingError": error}}


def test_attachment_block_is_one_hook_block_event() -> None:
    failed = {"type": "tool_result", "tool_use_id": "t1", "is_error": True, "content": "Too many reads"}
    events = labelled([_blocking("PreToolUse:Read", "t1"), _user([failed])])
    assert [(e.kind.value, e.name) for e in events] == [("hook_block", "PreToolUse:Read")]


def test_stop_block_is_not_an_event() -> None:
    assert labelled([_blocking("Stop", "s1")]) == ()


def test_api_errors_do_not_shift_the_labels() -> None:
    api_error: dict[str, object] = {
        "type": "assistant",
        "isApiErrorMessage": True,
        "error": "overloaded",
        "message": {},
    }
    results: list[dict[str, object]] = [
        {"type": "tool_result", "tool_use_id": "t1", "is_error": True, "content": "Exit code 1"},
        {"type": "tool_result", "tool_use_id": "t2", "is_error": True, "content": "PreToolUse:Bash hook error: no"},
    ]
    events = labelled([api_error, _user(results)])
    assert [(e.kind.value, e.name) for e in events] == [
        ("error", "api_error"),
        ("error", None),
        ("hook_block", "PreToolUse:Bash"),
    ]
