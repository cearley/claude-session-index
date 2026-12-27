"""The subagent pure pass (A2 D2): parent calls, metadata fields, the link precedence, the prompt and how a
child ended, against the fixture set in tests/fixtures/subagents/ and small hand-built entries."""

from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

import pytest

from session_index import subagent_shape
from session_index.records import AgentCall, AgentEnd, AgentMeta

PROJECT = Path(__file__).parent / "fixtures" / "subagents" / "-Users-testuser-work-demo-project"
SESSION = "5ab0c0de-0000-4000-8000-0000000000a2"
SUBAGENTS = PROJECT / SESSION / "subagents"


def _entries(path: Path) -> list[dict[str, object]]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _meta(agent_id: str) -> AgentMeta | None:
    path = SUBAGENTS / f"agent-{agent_id}.meta.json"
    return subagent_shape.meta_from(json.loads(path.read_text())) if path.exists() else None


@pytest.fixture(scope="module")
def calls() -> tuple[AgentCall, ...]:
    return subagent_shape.agent_calls(_entries(PROJECT / f"{SESSION}.jsonl"))


def _link(calls: tuple[AgentCall, ...], agent_id: str) -> tuple[AgentMeta | None, AgentCall | None]:
    meta = _meta(agent_id)
    return meta, subagent_shape.find_call(calls, agent_id, meta)


# --- How a child links to its parent ---


def test_meta_gives_type_and_task(calls: tuple[AgentCall, ...]) -> None:
    meta, call = _link(calls, "a1f0001")
    assert subagent_shape.described(meta, call) == ("Explore", "Find the parser")


def test_parent_call_gives_type_without_meta(calls: tuple[AgentCall, ...]) -> None:
    meta, call = _link(calls, "a2f0002")
    assert meta is None
    assert call is not None and call.tool_use_id == "toolu_p2"
    assert subagent_shape.described(meta, call) == ("general-purpose", "Survey the docs")


def test_skill_call_links_fork(calls: tuple[AgentCall, ...]) -> None:
    meta, call = _link(calls, "a4f0004")
    assert meta is None
    assert subagent_shape.described(meta, call) == ("skill:review", "auth.py")


def test_call_found_through_meta_tool_use_id(calls: tuple[AgentCall, ...]) -> None:
    # The failed call's result is an error string with no agentId; the metadata's toolUseId finds it.
    meta, call = _link(calls, "a8f0008")
    assert meta is not None and meta.tool_use_id == "toolu_p8"
    assert call is not None and call.tool_use_id == "toolu_p8"
    assert call.agent_id is None
    assert call.agent_type == "general-purpose"  # no subagent_type in the input


def test_unlinked_child_indexed(calls: tuple[AgentCall, ...]) -> None:
    meta, call = _link(calls, "a9f0009")
    assert (meta, call) == (None, None)
    assert subagent_shape.described(meta, call) == (None, None)


def test_meta_fields_precede_the_call() -> None:
    call = AgentCall(
        tool_use_id="t1",
        agent_id="ab12",
        agent_type="general-purpose",
        description="From the call",
        is_error=False,
        completed=True,
    )
    meta = subagent_shape.meta_from({"agentType": "Explore"})
    # A field the metadata lacks still comes from the call.
    assert subagent_shape.described(meta, call) == ("Explore", "From the call")


def test_agent_id_match_precedes_tool_use_id() -> None:
    by_id = AgentCall(
        tool_use_id="t1", agent_id="ab12", agent_type="Explore", description=None, is_error=False, completed=True
    )
    by_use = AgentCall(
        tool_use_id="t2", agent_id=None, agent_type="Plan", description=None, is_error=False, completed=False
    )
    meta = subagent_shape.meta_from({"toolUseId": "t2"})
    assert subagent_shape.find_call((by_use, by_id), "ab12", meta) is by_id
    assert subagent_shape.find_call((by_use, by_id), "zz99", meta) is by_use
    assert subagent_shape.find_call((by_use, by_id), "zz99", None) is None


def test_nested_and_team_fields_come_from_meta() -> None:
    nested = _meta("a3f0003")
    team = _meta("aux-writer-7f0007ab")
    assert nested is not None and nested.parent_agent_id == "a1f0001"
    assert team is not None and team.team_name == "ux"
    assert team.parent_agent_id is None


# --- the parent's calls ---


def _assistant(*blocks: dict[str, object]) -> dict[str, object]:
    return {"type": "assistant", "message": {"role": "assistant", "content": list(blocks)}}


def _result(tool_use_id: str, outcome: object = None, *, is_error: bool = False) -> dict[str, object]:
    block: dict[str, object] = {"type": "tool_result", "tool_use_id": tool_use_id, "content": "x"}
    if is_error:
        block["is_error"] = True
    entry: dict[str, object] = {"type": "user", "message": {"role": "user", "content": [block]}}
    if outcome is not None:
        entry["toolUseResult"] = outcome
    return entry


def _use(tool_use_id: str, name: str, **inp: object) -> dict[str, object]:
    return {"type": "tool_use", "id": tool_use_id, "name": name, "input": inp}


def test_fixture_calls(calls: tuple[AgentCall, ...]) -> None:
    by_use = {c.tool_use_id: c for c in calls}
    assert set(by_use) == {"toolu_p1", "toolu_p2", "toolu_s1", "toolu_p5", "toolu_p6", "toolu_p7", "toolu_p8"}
    assert by_use["toolu_p1"].agent_id == "a1f0001"
    assert by_use["toolu_p7"].agent_id == "aux-writer-7f0007ab"
    assert by_use["toolu_p8"].is_error


def test_task_calls_and_streamed_duplicates() -> None:
    entries = [
        _assistant(_use("t1", "Task", subagent_type="Explore", description="Old name")),
        _assistant(_use("t1", "Task", subagent_type="Explore", description="Old name")),  # a streamed chunk
        _result("t1", {"status": "completed", "agentId": "ab12"}),
    ]
    (call,) = subagent_shape.agent_calls(entries)
    assert (call.agent_id, call.agent_type, call.description, call.completed) == ("ab12", "Explore", "Old name", True)


def test_other_tools_and_skill_without_name_ignored() -> None:
    entries = [_assistant(_use("t1", "Read", file_path="/x"), _use("t2", "Skill", args="no skill named"))]
    assert subagent_shape.agent_calls(entries) == ()


def test_call_without_result() -> None:
    (call,) = subagent_shape.agent_calls([_assistant(_use("t1", "Agent", description="Pending"))])
    assert (call.agent_id, call.is_error, call.completed) == (None, False, False)


@pytest.mark.parametrize(
    ("outcome", "completed"),
    [
        ({"status": "completed", "agentId": "ab12"}, True),
        ({"status": "async_launched", "agentId": "ab12"}, False),
        ({"status": "teammate_spawned", "agentId": "ab12"}, False),
        ({"status": "forked", "agentId": "ab12", "background": True}, False),
        ({"status": "forked", "agentId": "ab12"}, True),
        (None, True),  # older results carry no toolUseResult
    ],
)
def test_completed_means_more_than_a_launch(outcome: object, completed: bool) -> None:
    entries = [_assistant(_use("t1", "Agent")), _result("t1", outcome)]
    (call,) = subagent_shape.agent_calls(entries)
    assert call.completed is completed


def test_outcome_ignored_when_an_entry_holds_two_results() -> None:
    two = _result("t1", {"status": "completed", "agentId": "ab12"})
    message = two["message"]
    assert isinstance(message, dict)
    message["content"] = [
        {"type": "tool_result", "tool_use_id": "t1", "content": "x"},
        {"type": "tool_result", "tool_use_id": "t2", "content": "y"},
    ]
    entries = [_assistant(_use("t1", "Agent"), _use("t2", "Agent")), two]
    # Neither call is credited with the outcome, and neither counts as completed: the result can't be told apart.
    assert {(c.agent_id, c.completed) for c in subagent_shape.agent_calls(entries)} == {(None, False)}


# --- metadata ---


def test_meta_from_reads_only_well_typed_fields() -> None:
    meta = subagent_shape.meta_from(
        {
            "agentType": 3,
            "description": "",
            "toolUseId": "t1",
            "finished": "yes",
            "stoppedByUser": True,
            "parentAgentId": None,
            "teamName": "ux",
        }
    )
    assert meta == AgentMeta(
        agent_type=None,
        description=None,
        tool_use_id="t1",
        finished=False,
        stopped_by_user=True,
        parent_agent_id=None,
        team_name="ux",
    )


@pytest.mark.parametrize("obj", [[], "text", 3, None])
def test_meta_that_is_not_an_object_is_absent(obj: object) -> None:
    assert subagent_shape.meta_from(obj) is None


# --- How a child ended ---


def test_how_it_ended(calls: tuple[AgentCall, ...]) -> None:
    ended = {aid: subagent_shape.how_it_ended(*_link(calls, aid)) for aid in ("a1f0001", "a8f0008", "a9f0009")}
    assert ended == {"a1f0001": AgentEnd.FINISHED, "a8f0008": AgentEnd.FAILED, "a9f0009": AgentEnd.NOT_OBSERVED}


def test_stopped_by_user(calls: tuple[AgentCall, ...]) -> None:
    assert subagent_shape.how_it_ended(*_link(calls, "a6f0006")) is AgentEnd.STOPPED


def test_completed_result_without_meta_is_finished(calls: tuple[AgentCall, ...]) -> None:
    assert subagent_shape.how_it_ended(*_link(calls, "a2f0002")) is AgentEnd.FINISHED
    assert subagent_shape.how_it_ended(*_link(calls, "a4f0004")) is AgentEnd.FINISHED


def test_launch_only_is_not_observed(calls: tuple[AgentCall, ...]) -> None:
    # A teammate's spawn result says it started, not that it finished, and its metadata has no `finished`.
    assert subagent_shape.how_it_ended(*_link(calls, "aux-writer-7f0007ab")) is AgentEnd.NOT_OBSERVED


def test_stopped_wins_over_failed() -> None:
    failed = AgentCall(
        tool_use_id="t1", agent_id="ab12", agent_type="Explore", description=None, is_error=True, completed=False
    )
    meta = subagent_shape.meta_from({"stoppedByUser": True, "finished": True})
    assert subagent_shape.how_it_ended(meta, failed) is AgentEnd.STOPPED
    assert subagent_shape.how_it_ended(subagent_shape.meta_from({"finished": True}), failed) is AgentEnd.FAILED


# --- Prompt ---


def test_prompt_cut_to_300() -> None:
    entries = _entries(SUBAGENTS / "agent-a5f0005.jsonl")
    assert entries[0]["type"] == "attachment"  # the prompt is the first user entry, not the first entry
    message = entries[1]["message"]
    assert isinstance(message, dict)
    full = message["content"]
    assert isinstance(full, str) and len(full) == 1000
    assert subagent_shape.child_prompt(entries) == full[:300]


def test_teammate_prompt_unwrapped() -> None:
    entries = _entries(SUBAGENTS / "agent-aux-writer-7f0007ab.jsonl")
    assert subagent_shape.child_prompt(entries) == "Draft the copy."


def test_prompt_cleaned_and_absent() -> None:
    wrapped = {"type": "user", "message": {"content": "<system-reminder>noise</system-reminder>Do the task."}}
    assert subagent_shape.child_prompt([wrapped]) == "Do the task."
    assert subagent_shape.child_prompt([{"type": "assistant", "message": {"content": []}}]) is None
    noise = {"type": "user", "message": {"content": "<system-reminder>only noise</system-reminder>"}}
    later = {"type": "user", "message": {"content": "Not the first user entry."}}
    assert subagent_shape.child_prompt([noise, later]) is None


def test_subagent_shape_imports_only_records_text_and_stdlib() -> None:
    tree = ast.parse(Path(subagent_shape.__file__).read_text())
    relative: set[str] = set()
    absolute: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.level:
                relative.update(node.module and [node.module] or [a.name for a in node.names])
            else:
                absolute.add(node.module or "")
        elif isinstance(node, ast.Import):
            absolute.update(a.name for a in node.names)
    assert relative == {"records", "text"}
    assert {m.split(".")[0] for m in absolute} - {"records", "text", "__future__"} <= sys.stdlib_module_names
