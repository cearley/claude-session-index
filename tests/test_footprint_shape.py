"""The context-footprint pure pass (A3 D2-D6): turns from usage, pieces and the turn each goes into, their kinds
and names, and the fixed overhead from request shapes. Fixture entries copy the field sets of live transcripts,
with their text shortened."""

from __future__ import annotations

import ast
import sys
from pathlib import Path

from session_index import footprint_shape
from session_index.records import Footprint, Piece, PieceKind

K = PieceKind


def assistant(mid: str, content: list[dict] | None = None, *, model: str = "claude-opus-5-5", **usage: int) -> dict:
    tokens = {
        "input_tokens": usage.get("inp", 1),
        "cache_read_input_tokens": usage.get("read", 0),
        "cache_creation_input_tokens": usage.get("create", 0),
        "output_tokens": usage.get("out", 1),
    }
    return {
        "type": "assistant",
        "timestamp": "2026-12-21T10:00:00Z",
        "message": {"id": mid, "model": model, "content": content or [{"type": "text", "text": "ok"}], "usage": tokens},
    }


def tool_use(tid: str, name: str, inp: dict | None = None) -> dict:
    return {"type": "tool_use", "id": tid, "name": name, "input": inp or {}}


def result(tid: str, content: object) -> dict:
    return {
        "type": "user",
        "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": tid, "content": content}]},
    }


def prompt(text: str, **fields: object) -> dict:
    return {"type": "user", "message": {"role": "user", "content": text}, **fields}


def attachment(atype: str, rendered: str | None, **fields: object) -> dict:
    entry: dict = {"type": "attachment", "attachment": {"type": atype, **fields}}
    if rendered is not None:
        entry["rendered"] = [{"content": rendered}]
        entry["renderedRole"] = "user"
    return entry


def request(shape_hash: str | None = None, source: str = "repl_main_thread") -> dict:
    return {"type": "api-request", "querySource": source, "shapeHash": shape_hash}


def shape(shape_hash: str, system: str, tools: list[dict]) -> dict:
    return {
        "type": "api-request-shape",
        "shapeHash": shape_hash,
        "shape": {"system": [{"type": "text", "text": system}], "tools": tools},
    }


def tool_def(name: str, desc: str = "d") -> dict:
    return {"name": name, "description": desc, "input_schema": {"type": "object"}}


def at(fp: Footprint, turn: int) -> list[Piece]:
    return [p for p in fp.pieces if p.turn == turn]


def kinds(fp: Footprint, turn: int) -> list[tuple[PieceKind, str | None]]:
    return [(p.kind, p.name) for p in at(fp, turn)]


# --- Turns and context size ---------------------------------------------------------------------------------------


def test_context_size_from_usage() -> None:
    fp = footprint_shape.measure([assistant("m1"), assistant("m2", inp=10, read=40000, create=2500)])
    t = fp.turns[1]
    assert (t.turn, t.input_tokens, t.cache_read_tokens, t.cache_creation_tokens) == (2, 10, 40000, 2500)
    assert t.input_tokens + t.cache_read_tokens + t.cache_creation_tokens == 42510
    assert t.model == "claude-opus-5-5"
    assert t.ts == "2026-12-21T10:00:00Z"


def test_streamed_chunks_one_turn() -> None:
    chunks = [
        assistant("m1", [{"type": "text", "text": "a"}]),
        assistant("m1", [tool_use("t1", "Read")]),
        assistant("m1", [tool_use("t2", "Grep")]),
    ]
    fp = footprint_shape.measure(chunks)
    assert [t.turn for t in fp.turns] == [1]


def test_synthetic_not_a_turn() -> None:
    fp = footprint_shape.measure([assistant("m1"), assistant("s1", model="<synthetic>"), assistant("m2")])
    assert [t.turn for t in fp.turns] == [1, 2]
    assert fp.turns[1].input_tokens == 1


def test_assistant_without_usage_is_not_a_turn() -> None:
    no_usage = {"type": "assistant", "message": {"id": "m0", "content": [{"type": "text", "text": "x"}]}}
    fp = footprint_shape.measure([no_usage, assistant("m1")])
    assert [t.turn for t in fp.turns] == [1]


# --- Pieces and the turn they go into -----------------------------------------------------------------------------


def test_assistant_without_id_is_a_turn_of_its_own() -> None:
    one, two = assistant("x"), assistant("x")
    del one["message"]["id"], two["message"]["id"]
    fp = footprint_shape.measure([one, two])
    assert [t.turn for t in fp.turns] == [1, 2]


def test_tool_result_goes_into_next_turn() -> None:
    body = "line\n" * 40
    fp = footprint_shape.measure(
        [
            assistant("m1"),
            assistant("m2", [tool_use("t1", "Read", {"file_path": "/a"})]),
            assistant("m3"),
            result("t1", body),
            assistant("m4"),
        ]
    )
    assert (K.TOOL_RESULT, "Read") in kinds(fp, 4)
    piece = next(p for p in at(fp, 4) if p.kind is K.TOOL_RESULT)
    assert piece.size == len(body.encode())


def test_nothing_after_last_turn() -> None:
    fp = footprint_shape.measure([prompt("hello"), assistant("m1"), prompt("unanswered")])
    assert kinds(fp, 1) == [(K.PROMPT, None)]
    assert all(p.turn == 1 for p in fp.pieces)
    assert len(fp.pieces) == 1


def test_nothing_after_last_turn_with_requests() -> None:
    fp = footprint_shape.measure([prompt("hello"), request(), assistant("m1"), prompt("again"), request()])
    assert kinds(fp, 1) == [(K.PROMPT, None)]
    assert len(fp.pieces) == 1


def test_piece_after_request_goes_to_next_turn() -> None:
    entries = [
        prompt("go"),
        request(),
        assistant("m1"),
        request(),
        attachment("total_tokens_reminder", "<system-reminder>tokens used</system-reminder>"),
        assistant("m2"),
        request(),
        assistant("m3"),
    ]
    fp = footprint_shape.measure(entries)
    # turn 2's request came before the reminder; the reminder goes with turn 3's request, after m2's own output
    assert (K.REMINDER, "total_tokens_reminder") not in kinds(fp, 2)
    assert (K.REMINDER, "total_tokens_reminder") in kinds(fp, 3)


def test_unanswered_request_keeps_pieces() -> None:
    entries = [
        prompt("go"),
        request(),
        assistant("m1", [tool_use("t1", "Bash")]),
        result("t1", "out"),
        request(),
        request(),
        assistant("m2"),
    ]
    fp = footprint_shape.measure(entries)
    assert (K.TOOL_RESULT, "Bash") in kinds(fp, 2)


def test_without_requests_pieces_go_into_next_turn() -> None:
    fp = footprint_shape.measure([prompt("go"), assistant("m1"), prompt("again"), assistant("m2")])
    assert kinds(fp, 1) == [(K.PROMPT, None)]
    assert kinds(fp, 2) == [(K.ASSISTANT, None), (K.PROMPT, None)]


# --- Kinds of conversation pieces ---------------------------------------------------------------------------------


def test_assistant_output_next_turn() -> None:
    text = "x" * 1500
    call = tool_use("t1", "Bash", {"command": "ls"})
    call_size = len("Bash") + len('{"command":"ls"}')
    thinking = {"type": "thinking", "thinking": "", "signature": "s" * 5000}
    fp = footprint_shape.measure([assistant("m5", [thinking, {"type": "text", "text": text}, call]), assistant("m6")])
    assert [(p.kind, p.size) for p in at(fp, 2)] == [(K.ASSISTANT, 1500 + call_size)]


def test_streamed_chunks_make_one_assistant_piece() -> None:
    chunks = [assistant("m1", [{"type": "text", "text": "abc"}]), assistant("m1", [{"type": "text", "text": "de"}])]
    fp = footprint_shape.measure([*chunks, assistant("m2")])
    assert [(p.kind, p.size) for p in at(fp, 2)] == [(K.ASSISTANT, 5)]


def test_compaction_summary_kind() -> None:
    summary = prompt("This session is being continued from a previous conversation...", isCompactSummary=True)
    fp = footprint_shape.measure([summary, assistant("m1")])
    assert kinds(fp, 1) == [(K.COMPACTION, None)]


def test_slash_command_and_interrupt_are_prompts() -> None:
    slash = prompt("<command-name>/clear</command-name>\n<command-args></command-args>")
    interrupt = prompt("[Request interrupted by user]")
    fp = footprint_shape.measure([slash, interrupt, assistant("m1")])
    assert kinds(fp, 1) == [(K.PROMPT, None), (K.PROMPT, None)]


# --- Kinds of tool results ----------------------------------------------------------------------------------------


def test_mcp_result_kind() -> None:
    entries = [
        assistant("m1", [tool_use("t1", "mcp__basic-memory__bm_search", {"query": "x"})]),
        result("t1", [{"type": "text", "text": "hits"}]),
        assistant("m2"),
    ]
    fp = footprint_shape.measure(entries)
    assert kinds(fp, 2)[-1] == (K.MCP_RESULT, "mcp__basic-memory__bm_search")
    assert at(fp, 2)[-1].size == 4


def test_result_of_unknown_call_has_no_name() -> None:
    fp = footprint_shape.measure([result("missing", "out"), assistant("m1")])
    assert kinds(fp, 1) == [(K.TOOL_RESULT, None)]


def test_images_and_documents_add_nothing() -> None:
    content = [
        {"type": "text", "text": "ab"},
        {"type": "image", "source": {"data": "x" * 900}},
        {"type": "document", "source": {}},
    ]
    fp = footprint_shape.measure([assistant("m1", [tool_use("t1", "Read")]), result("t1", content), assistant("m2")])
    assert at(fp, 2)[-1].size == 2


# --- Kinds of meta user entries -----------------------------------------------------------------------------------


def test_skill_body_by_source_tool_use() -> None:
    call = tool_use("toolu_1", "Skill", {"skill": "opsx:propose", "args": "x"})
    body = {
        "type": "user",
        "isMeta": True,
        "sourceToolUseID": "toolu_1",
        "turnCompanion": True,
        "message": {"role": "user", "content": [{"type": "text", "text": "Propose a new change - create the change"}]},
    }
    fp = footprint_shape.measure([assistant("m1", [call]), body, assistant("m2")])
    assert (K.SKILL, "opsx:propose") in kinds(fp, 2)
    assert (K.PROMPT, None) not in kinds(fp, 2)


def test_skill_body_kind() -> None:
    body = {
        "type": "user",
        "isMeta": True,
        "invokedSkill": {"name": "opsx:propose", "path": "plugin:opsx:propose"},
        "rowSource": "local",
        "message": {"role": "user", "content": [{"type": "text", "text": "Base directory for this skill: /x\n\nBody"}]},
    }
    fp = footprint_shape.measure([body, assistant("m1")])
    assert kinds(fp, 1) == [(K.SKILL, "opsx:propose")]


def test_hook_feedback_kind() -> None:
    feedback = prompt(
        "Stop hook feedback:\n[bash gate.sh]: GATE FAILED.",
        isMeta=True,
        hookText=True,
        hookTextLead="The text below is the output of a hook",
        hookFeedback={"event": "Stop", "text_at": 20},
        rowSource="hook",
    )
    older = prompt(
        "Stop hook feedback:\n[OMC] Context at 88%",
        isMeta=True,
        hookText=True,
        hookKinds=["PluginHookText third_party"],
    )
    fp = footprint_shape.measure([feedback, older, assistant("m1")])
    assert kinds(fp, 1) == [(K.HOOK, "Stop"), (K.HOOK, "Stop")]


def test_peer_message_is_other() -> None:
    peer = prompt(
        'Another Claude session sent a message:\n<agent-message from="a1">done</agent-message>',
        isMeta=True,
        origin={"kind": "peer", "from": "a1"},
    )
    fp = footprint_shape.measure([peer, assistant("m1")])
    assert kinds(fp, 1) == [(K.OTHER, None)]


def test_meta_entry_without_fields_is_classified_by_text() -> None:
    caveat = prompt(
        "<local-command-caveat>Caveat: the messages below were generated</local-command-caveat>", isMeta=True
    )
    fp = footprint_shape.measure([caveat, assistant("m1")])
    assert kinds(fp, 1) == [(K.OTHER, None)]


# --- Kinds of injected context ------------------------------------------------------------------------------------


def test_meta_field_order() -> None:
    call = tool_use("toolu_1", "Skill", {"skill": "s1"})
    both = [
        prompt("summary", isMeta=True, isCompactSummary=True, hookFeedback={"event": "Stop"}),
        prompt("Stop hook feedback: x", isMeta=True, hookText=True, sourceToolUseID="toolu_1"),
        prompt("body", isMeta=True, sourceToolUseID="toolu_1", origin={"kind": "peer"}),
        prompt("Another Claude session sent a message", isMeta=True, hookText=False, origin={"kind": "peer"}),
    ]
    fp = footprint_shape.measure([assistant("m1", [call]), *both, assistant("m2")])
    assert kinds(fp, 2)[1:] == [(K.COMPACTION, None), (K.HOOK, "Stop"), (K.SKILL, "s1"), (K.OTHER, None)]


def test_rendered_attachment_is_reminder() -> None:
    fp = footprint_shape.measure([attachment("skill_listing", "s" * 9000, skillCount=3), assistant("m1")])
    assert [(p.kind, p.name, p.size) for p in fp.pieces] == [(K.REMINDER, "skill_listing", 9000)]


def test_hook_attachment_kind() -> None:
    hook = attachment(
        "hook_additional_context",
        "context",
        hookName="SessionStart",
        hookEvent="SessionStart",
        toolUseID="SessionStart",
    )
    named = attachment("hook_blocking_error", "blocked", hookName="PreToolUse:Bash")
    fp = footprint_shape.measure([hook, named, assistant("m1")])
    assert kinds(fp, 1) == [(K.HOOK, "SessionStart"), (K.HOOK, "PreToolUse:Bash")]


def test_rendered_block_list_measured() -> None:
    entry = {
        "type": "attachment",
        "attachment": {"type": "date"},
        "rendered": [{"content": [{"type": "text", "text": "abc"}]}, {"content": "de"}],
    }
    fp = footprint_shape.measure([entry, assistant("m1")])
    assert fp.pieces[0].size == 5


# --- Inline reminders and what isn't measured ---------------------------------------------------------------------


def test_inline_reminder_split_out() -> None:
    reminder = "<system-reminder>" + "r" * (300 - len("<system-reminder></system-reminder>")) + "</system-reminder>"
    out = "o" * 1000
    fp = footprint_shape.measure(
        [assistant("m1", [tool_use("t1", "Read")]), result("t1", out + reminder), assistant("m2")]
    )
    pieces = [(p.kind, p.name, p.size) for p in at(fp, 2) if p.kind is not K.ASSISTANT]
    assert pieces == [(K.TOOL_RESULT, "Read", 1000), (K.REMINDER, "inline", 300)]


def test_prompt_of_only_reminders_adds_only_reminders() -> None:
    fp = footprint_shape.measure([prompt("<system-reminder>a</system-reminder>"), assistant("m1")])
    assert kinds(fp, 1) == [(K.REMINDER, "inline")]


def test_reminders_mid_text_keep_order() -> None:
    first, second = "<system-reminder>aa</system-reminder>", "<system-reminder>bbbb</system-reminder>"
    fp = footprint_shape.measure([prompt("x" + first + "yy" + second + "z"), assistant("m1")])
    assert [(p.kind, p.size) for p in fp.pieces] == [(K.PROMPT, 4), (K.REMINDER, len(first)), (K.REMINDER, len(second))]


def test_reminder_tags_with_attributes() -> None:
    block = '<system-reminder id="r1">note</system-reminder id="r1">'
    fp = footprint_shape.measure([prompt("hi " + block), assistant("m1")])
    assert [(p.kind, p.name, p.size) for p in fp.pieces] == [(K.PROMPT, None, 3), (K.REMINDER, "inline", len(block))]


def test_whitespace_around_reminders_keeps_its_kind() -> None:
    fp = footprint_shape.measure([prompt("<system-reminder>a</system-reminder>\n\n"), assistant("m1")])
    assert [(p.kind, p.size) for p in fp.pieces] == [(K.REMINDER, 36), (K.OTHER, 2)]


def test_unrendered_attachment_skipped() -> None:
    hook = attachment("hook_success", None, hookName="SessionStart:clear", stdout="{}", exitCode=0)
    fp = footprint_shape.measure([hook, assistant("m1")])
    assert fp.pieces == ()


def test_thinking_not_measured() -> None:
    thinking = {"type": "thinking", "thinking": "", "signature": "s" * 5000}
    fp = footprint_shape.measure([assistant("m1", [thinking, {"type": "text", "text": "t" * 200}]), assistant("m2")])
    assert [(p.kind, p.size) for p in at(fp, 2)] == [(K.ASSISTANT, 200)]


def test_bytes_are_utf8() -> None:
    fp = footprint_shape.measure([prompt("héllo"), assistant("m1")])
    assert fp.pieces[0].size == 6


# --- Fixed overhead from request shapes ---------------------------------------------------------------------------


def test_shape_at_first_turn() -> None:
    tools = [tool_def(f"T{i}") for i in range(13)]
    fp = footprint_shape.measure([shape("h1", "s" * 7000, tools), prompt("go"), request("h1"), assistant("m1")])
    pieces = at(fp, 1)
    assert [(p.kind, p.size) for p in pieces if p.kind is K.SYSTEM] == [(K.SYSTEM, 7000)]
    assert sorted(p.name or "" for p in pieces if p.kind is K.TOOL_DEF) == sorted(f"T{i}" for i in range(13))
    t0 = next(p for p in pieces if p.name == "T0")
    assert t0.size == len('{"name":"T0","description":"d","input_schema":{"type":"object"}}')


def test_later_shape_adds_only_changes() -> None:
    base = [tool_def("Read"), tool_def("Bash")]
    grown = [*base, tool_def("mcp__bm__search"), tool_def("mcp__bm__read")]
    entries = [
        shape("h1", "sys", base),
        request("h1"),
        assistant("m1"),
        request("h1"),
        assistant("m2"),
        request("h1"),
        assistant("m3"),
        shape("h2", "sys", grown),
        request("h2"),
        assistant("m4"),
    ]
    fp = footprint_shape.measure(entries)
    assert [k for k in kinds(fp, 2) + kinds(fp, 3) if k[0] in (K.SYSTEM, K.TOOL_DEF)] == []
    assert sorted(k for k in kinds(fp, 4) if k[0] in (K.SYSTEM, K.TOOL_DEF)) == [
        (K.TOOL_DEF, "mcp__bm__read"),
        (K.TOOL_DEF, "mcp__bm__search"),
    ]


def test_changed_definition_and_system() -> None:
    entries = [
        shape("h1", "sys", [tool_def("Read", "old")]),
        request("h1"),
        assistant("m1"),
        shape("h2", "sys2", [tool_def("Read", "new and longer")]),
        request("h2"),
        assistant("m2"),
        shape("h3", "sys2", []),
        request("h3"),
        assistant("m3"),
    ]
    fp = footprint_shape.measure(entries)
    assert sorted(k for k in kinds(fp, 2) if k[0] in (K.SYSTEM, K.TOOL_DEF)) == [(K.SYSTEM, None), (K.TOOL_DEF, "Read")]
    assert [k for k in kinds(fp, 3) if k[0] in (K.SYSTEM, K.TOOL_DEF)] == []  # removed tools add nothing


def test_undefined_shape_adds_nothing() -> None:
    fp = footprint_shape.measure([request("nowhere"), assistant("m1")])
    assert fp.pieces == ()


def test_any_query_source_counts() -> None:
    entries = [shape("h1", "sys", [tool_def("Read")]), request("h1", source="sdk"), assistant("m1")]
    fp = footprint_shape.measure(entries)
    assert (K.SYSTEM, None) in kinds(fp, 1)


def test_shape_diff_against_last_known_shape() -> None:
    entries = [
        shape("h1", "sys", [tool_def("Read")]),
        request("h1"),
        assistant("m1"),
        request("unknown"),
        assistant("m2"),
        request("h1"),
        assistant("m3"),
    ]
    fp = footprint_shape.measure(entries)
    assert kinds(fp, 2) == [(K.ASSISTANT, None)]
    assert kinds(fp, 3) == [(K.ASSISTANT, None)]


# --- Boundary -----------------------------------------------------------------------------------------------------


def test_footprint_shape_imports_only_records_text_and_stdlib() -> None:
    tree = ast.parse(Path(footprint_shape.__file__).read_text())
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
