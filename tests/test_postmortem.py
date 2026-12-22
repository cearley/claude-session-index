"""One session's post-mortem (A4 D7), section by section: transcripts built from entries in live shapes, indexed, then
read back with `postmortem.load` and printed."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from session_index import postmortem, postmortem_cli
from session_index.indexer import SessionIndexer
from session_index.records import Postmortem

SID = "b00c0000-0000-4000-8000-00000000a4a4"
Entry = dict[str, object]
Build = Callable[..., Postmortem]


class Transcript:
    """Entries with a minute between each; `write` puts them where the indexer finds them."""

    def __init__(self, version: str = "2.1.353") -> None:
        self.version = version
        self.entries: list[Entry] = []

    def add(self, **fields: object) -> Transcript:
        minute = len(self.entries)
        base = {"sessionId": SID, "cwd": "/Users/testuser/work/demo-project", "version": self.version}
        self.entries.append(
            {**base, "timestamp": f"2026-12-01T{9 + minute // 60:02d}:{minute % 60:02d}:00.000Z", **fields}
        )
        return self

    def user(self, content: object, **fields: object) -> Transcript:
        return self.add(type="user", message={"role": "user", "content": content}, **fields)

    def call(self, tid: str, name: str, context: int = 10, **inputs: object) -> Transcript:
        usage = {"input_tokens": 0, "cache_read_input_tokens": context, "cache_creation_input_tokens": 0}
        content = [{"type": "tool_use", "id": tid, "name": name, "input": inputs}]
        message = {"id": f"m-{tid}", "model": "claude-x", "content": content, "usage": {**usage, "output_tokens": 1}}
        return self.add(type="assistant", message=message)

    def failed(self, tid: str, text: str, **fields: object) -> Transcript:
        return self.user([{"type": "tool_result", "tool_use_id": tid, "is_error": True, "content": text}], **fields)

    def denied(self, tid: str) -> Transcript:
        decision = {"decision": "reject", "source": "config", "reasonType": "classifier"}
        return self.failed(tid, "Denied.", permissionDecision=decision)

    def hook(self, atype: str, name: str, **fields: object) -> Transcript:
        body = {"type": atype, "hookName": name, "hookEvent": name.split(":")[0], "toolUseID": "x", **fields}
        return self.add(type="attachment", attachment=body)

    def compact(self, trigger: str) -> Transcript:
        return self.add(type="system", subtype="compact_boundary", compactMetadata={"trigger": trigger})

    def text(self) -> str:
        return "".join(json.dumps(e) + "\n" for e in self.entries)


@pytest.fixture
def build(indexer: SessionIndexer, project_dir: Path) -> Build:
    def go(session: Transcript, **children: Transcript) -> Postmortem:
        (project_dir / f"{SID}.jsonl").write_text(session.text())
        for agent_id, child in children.items():
            folder = project_dir / SID / "subagents"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f"agent-{agent_id}.jsonl").write_text(child.text())
        assert indexer.index_incremental()["errors"] == 0
        found = postmortem.load(indexer.conn, SID)
        assert found is not None
        return found

    return go


def test_skill_order(build: Build) -> None:
    t = Transcript().user("go").call("t1", "Skill", skill="b").call("t2", "Read")
    t.user("<command-name>/a</command-name><command-args></command-args>").call("t3", "Skill", skill="b")
    found = build(t)
    assert [(s.name, s.uses, s.first_ts) for s in found.skills] == [
        ("b", 2, "2026-12-01T09:01:00.000Z"),
        ("/a", 1, "2026-12-01T09:03:00.000Z"),
    ]
    assert postmortem_cli.skills(found) == ["  2026-12-01 09:01  b  ×2", "  2026-12-01 09:03  /a  ×1"]


def test_skill_size_comes_from_the_footprint(build: Build) -> None:
    t = Transcript().user("go").call("t1", "Skill", skill="b")
    t.user("Base directory for this skill: /x", isMeta=True, sourceToolUseID="t1").call("t2", "Read")
    (skill,) = build(t).skills
    assert skill.size == len("Base directory for this skill: /x")


def test_mcp_by_server(build: Build) -> None:
    search, read = "mcp__basic-memory__bm_search", "mcp__basic-memory__bm_read"
    t = Transcript().call("t1", search).call("t2", search).failed("t2", "Exit").call("t3", read).denied("t3")
    t.call("t4", "mcp__other__x").call("t5", "Read")
    found = build(t)
    assert [(m.server, m.calls, m.failed, m.tools) for m in found.mcp] == [
        ("basic-memory", 3, 2, (("bm_search", 2), ("bm_read", 1))),
        ("other", 1, 0, (("x", 1),)),
    ]
    assert postmortem_cli.mcp(found) == [
        "  basic-memory  3 calls, 2 failed: bm_search ×2, bm_read ×1",
        "  other  1 call, 0 failed: x ×1",
    ]


def test_blocked_mcp_call_failed(build: Build) -> None:
    t = Transcript().call("t1", "mcp__s__x").failed("t1", "PreToolUse:mcp__s__x hook error: no")
    assert [(m.server, m.failed) for m in build(t).mcp] == [("s", 1)]


def test_repeated_hook_errors_collapse(build: Build) -> None:
    t = Transcript().user("go")
    for more in ("", "\nline 2", "\nline 3"):
        t.hook("hook_non_blocking_error", "PostToolUse:Edit", command="lint.sh", stderr=f"No such file{more}")
    t.hook("hook_success", "PostToolUse:Edit", command="lint.sh")
    t.hook("hook_non_blocking_error", "PostToolUse:Edit", command="other.sh", stderr="No such file")
    assert postmortem_cli.hooks(build(t)) == [
        "  PostToolUse:Edit  1 ran, 4 error",
        "  Blocks, errors and cancellations:",
        "    2026-12-01 09:01  PostToolUse:Edit error ×3  lint.sh · No such file",
        "    2026-12-01 09:05  PostToolUse:Edit error  other.sh · No such file",
    ]


def test_hook_bytes_by_event(build: Build) -> None:
    t = Transcript().user("go")
    for name, text in (("PreToolUse:Bash", "12345"), ("PreToolUse:Read", "123"), ("Stop", "1")):
        t.hook("hook_additional_context", name, content=[text])
        t.entries[-1]["rendered"] = [{"content": text}]
    t.call("t1", "Read")
    assert "  Added to the session's context: PreToolUse 8 B, Stop 1 B" in postmortem_cli.hooks(build(t))


def test_guardrails_in_order(build: Build) -> None:
    t = Transcript().call("t1", "Bash").failed("t1", "PreToolUse:Bash hook error: [guard.sh]: Not here\nor there")
    t.user([{"type": "text", "text": "[Request interrupted by user]"}]).call("t2", "Bash").denied("t2")
    t.hook("hook_blocking_error", "Stop", blockingError={"blockingError": "Run the tests", "command": "gate.sh"})
    assert postmortem_cli.guardrails(build(t)) == [
        "  2026-12-01 09:01  Bash blocked by PreToolUse:Bash [guard.sh] → interrupt: Not here or there",
        "  2026-12-01 09:04  Bash denied by classifier: Denied.",
        "  2026-12-01 09:05  end of turn blocked by Stop [gate.sh]: Run the tests",
        "  Total: 2 hook blocks, 1 denied by classifier",
    ]


def test_other_failures_counted_apart(build: Build) -> None:
    t = Transcript().call("t1", "Bash").failed("t1", "PreToolUse:Bash hook error: no")
    for tid in ("t2", "t3"):
        t.call(tid, "Bash").failed(tid, "Exit code 1")
    t.add(type="assistant", isApiErrorMessage=True, error="overloaded", message={"content": []})
    lines = postmortem_cli.guardrails(build(t))
    assert lines[1:] == ["  Total: 1 hook block", "  Other failed results: Bash ×2"]


def test_friction_is_the_sessions_own(build: Build) -> None:
    t = Transcript().user("go").call("t1", "Bash").failed("t1", "Exit code 1")
    child = Transcript().user("task").call("c1", "Bash").failed("c1", "Exit code 1")
    assert postmortem_cli.friction(build(t, a1=child)) == ["  0 interrupts, 1 tool error, 0 questions, 0 corrections"]


def test_footprint_peak_and_last(build: Build) -> None:
    t = Transcript().user("go").call("t1", "Read", 10_000).call("t2", "Read", 90_000).call("t3", "Read", 30_000)
    found = build(t)
    assert found.footprint is not None
    assert (found.footprint.last, found.footprint.peak, found.footprint.peak_turn) == (30_000, 90_000, 2)
    lines = postmortem_cli.context(found, 2.0)
    assert lines[0] == "  30,000 tokens at the last of 3 turns, peak 90,000 at turn 2"
    assert "  prompt  2 B, ~1 tokens in 1" in lines


def test_footprint_shows_three_groups_over_the_whole_session(build: Build) -> None:
    """Not the top three of each segment: the context drops once here."""
    t = Transcript().user("go").call("t1", "Read", 90_000)
    for n, tool in enumerate(("Bash", "Grep", "Glob", "Edit"), start=2):
        t.call(f"t{n}", tool, 10_000).user([{"type": "tool_result", "tool_use_id": f"t{n}", "content": "x" * 1000 * n}])
    footprint = build(t.call("t9", "Read", 20_000)).footprint
    assert footprint is not None
    assert [(g.name, g.size) for g in footprint.top] == [("Edit", 5000), ("Glob", 4000), ("Grep", 3000)]


def test_no_footprint(build: Build) -> None:
    found = build(Transcript().user("go"))
    assert found.footprint is None
    assert postmortem_cli.context(found, 2.5) == ["  No footprint recorded for this session."]


def test_compaction_sizes(build: Build) -> None:
    t = Transcript().compact("manual").call("t1", "Read", 150_000).compact("auto").call("t2", "Read", 20_000)
    assert postmortem_cli.compactions(build(t)) == [
        "  2026-12-01 09:00  manual",
        "  2026-12-01 09:02  auto  150,000 → 20,000 tokens",
    ]


def test_child_counts(build: Build) -> None:
    child = Transcript().user("Look around").hook("hook_success", "PreToolUse:Bash", command="log.sh")
    child.call("c1", "Bash").failed("c1", "PreToolUse:Bash hook error: no").call("c2", "Read").failed("c2", "missing")
    found = build(Transcript().user("go"), a1=child, a2=Transcript().user("Quiet"))
    lines = postmortem_cli.subagents(found)
    assert lines[0].endswith("a1: Look around · 1 hook run, 1 guardrail hit, 1 other failure, 2 tool errors")
    assert lines[1].endswith("a2: Quiet")
    assert postmortem_cli.guardrails(found)[0] == (
        "  2026-12-01 09:03  Bash blocked by PreToolUse:Bash (subagent a1): no"
    )
    assert postmortem_cli.hooks(found) == ["  PreToolUse:Bash  1 ran"]


def test_older_version_notes(build: Build) -> None:
    found = build(Transcript("2.1.140").user("go").call("t1", "Read"))
    assert postmortem_cli.guardrails(found)[0] == f"  {postmortem_cli.TEXT_ONLY}"
    assert postmortem_cli.context(found, 2.5)[-1] == f"  {postmortem_cli.NO_SHAPES}"


@pytest.mark.parametrize(
    ("version", "noted"), [("2.1.321", True), ("2.1.322", False), ("2.1.99", True), ("3.0.0", False)]
)
def test_decision_note_by_version(build: Build, version: str, noted: bool) -> None:
    lines = postmortem_cli.guardrails(build(Transcript(version).user("go")))
    assert (f"  {postmortem_cli.TEXT_ONLY}" in lines) is noted


def test_stale_session_says_so(indexer: SessionIndexer, build: Build) -> None:
    build(Transcript().user("go").hook("hook_success", "Stop", command="x.sh"))
    indexer.conn.execute("UPDATE sessions SET parser_version = 18")
    found = postmortem.load(indexer.conn, SID)
    assert found is not None
    assert postmortem_cli.hooks(found) == postmortem_cli.guardrails(found) == [f"  {postmortem_cli.STALE}"]


def test_empty_sections_say_none(build: Build) -> None:
    found = build(Transcript().user("go"))
    for section in ("skills", "mcp", "hooks", "guardrails", "compactions", "subagents"):
        assert getattr(postmortem_cli, section)(found) == ["  none"], section
