"""The hook pure pass (A4 D2-D5): hook runs from attachments and Stop summaries, guardrail hits (hook blocks and
denials) with their source, and what came after each. Fixture entries copy the field sets of live transcripts, with
their text shortened."""

from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest

from session_index import hook_shape
from session_index.records import DenialSource, FollowedBy, GuardrailHit, GuardrailKind, HookOutcome, HookRun

O = HookOutcome
S = DenialSource
TS = "2026-12-22T10:00:00Z"
PATTERNS = ("that's wrong", "revert")
USER_REJECTION = "The user doesn't want to proceed with this tool use. The tool use was rejected."


def attachment(atype: str, name: str, tid: str | None = "t1", **fields: object) -> dict:
    body: dict = {"type": atype, "hookName": name, "hookEvent": name.split(":")[0], **fields}
    if tid is not None:
        body["toolUseID"] = tid
    return {"type": "attachment", "timestamp": TS, "attachment": body}


def success(name: str, command: str, tid: str = "t1") -> dict:
    return attachment("hook_success", name, tid, command=command, exitCode=0, durationMs=12, stdout="{}", stderr="")


def blocking(name: str, message: str, command: str = "gate.sh", tid: str = "t1") -> dict:
    return attachment("hook_blocking_error", name, tid, blockingError={"blockingError": message, "command": command})


def summary(commands: list[str], errors: list[str] | None = None, **fields: object) -> dict:
    return {
        "type": "system",
        "subtype": "stop_hook_summary",
        "timestamp": TS,
        "toolUseID": "t1",
        "hookCount": len(commands),
        "hookInfos": [{"command": c, "durationMs": 21} for c in commands],
        "hookErrors": errors or [],
        "preventedContinuation": False,
        **fields,
    }


def call(tid: str, tool: str = "Bash") -> dict:
    return {
        "type": "assistant",
        "timestamp": TS,
        "message": {"id": f"m-{tid}", "content": [{"type": "tool_use", "id": tid, "name": tool, "input": {}}]},
    }


def failed(tid: str, text: str) -> dict:
    return {"type": "tool_result", "tool_use_id": tid, "is_error": True, "content": text}


def user(content: object, **fields: object) -> dict:
    return {"type": "user", "timestamp": TS, "message": {"role": "user", "content": content}, **fields}


def denied_call(text: str, tool: str = "Bash", tid: str = "t1", **fields: object) -> list[dict]:
    return [call(tid, tool), user([failed(tid, text)], **fields)]


def reject(source: str, reason_type: str | None = None, reason_code: str = "unknown") -> dict:
    decision = {"decision": "reject", "source": source, "reasonCode": reason_code}
    if reason_type is not None:
        decision["reasonType"] = reason_type
    return {"permissionDecision": decision}


def outcomes(entries: list[dict]) -> list[tuple[HookOutcome, str | None]]:
    return [(r.outcome, r.command) for r in hook_shape.runs(entries)]


def hits(entries: list[dict]) -> tuple[GuardrailHit, ...]:
    return hook_shape.guardrails(entries, PATTERNS).hits


def only_hit(entries: list[dict]) -> GuardrailHit:
    (hit,) = hits(entries)
    return hit


# --- Hook runs from attachments -----------------------------------------------------------------------------------


def test_hook_success_is_a_run() -> None:
    assert hook_shape.runs([success("PreToolUse:Bash", "check.sh")]) == (
        HookRun(
            ts=TS,
            hook_event="PreToolUse",
            hook_name="PreToolUse:Bash",
            tool_use_id="t1",
            outcome=O.RAN,
            command="check.sh",
            exit_code=0,
            duration_ms=12,
            message=None,
        ),
    )


def test_each_attachment_is_a_run() -> None:
    entries = [
        success("PostToolUse:Edit", "a.sh"),
        attachment("hook_additional_context", "PostToolUse:Edit", content=["note"]),
        attachment("hook_non_blocking_error", "PostToolUse:Edit", command="b.sh", exitCode=127, stderr="No such file"),
    ]
    assert outcomes(entries) == [(O.RAN, "a.sh"), (O.CONTEXT, None), (O.ERROR, "b.sh")]
    assert [r.message for r in hook_shape.runs(entries)] == [None, None, "No such file"]


def test_blocking_error_object() -> None:
    (run,) = hook_shape.runs([blocking("Stop", "Run the tests first")])
    assert (run.outcome, run.message, run.command) == (O.BLOCKED, "Run the tests first", "gate.sh")


def test_command_permissions_not_a_run() -> None:
    assert hook_shape.runs([{"type": "attachment", "attachment": {"type": "command_permissions"}}]) == ()


def test_messages_of_the_other_outcomes() -> None:
    entries = [
        attachment("hook_system_message", "UserPromptSubmit", content="heads up"),
        attachment("hook_stopped_continuation", "Stop", message="Stop hook prevented continuation"),
        attachment("hook_cancelled", "Stop", command="slow.sh", durationMs=60000, timedOut=True, timeoutMs=60000),
        attachment("hook_cancelled", "Stop"),
    ]
    assert [(r.outcome, r.message) for r in hook_shape.runs(entries)] == [
        (O.MESSAGE, "heads up"),
        (O.STOPPED, "Stop hook prevented continuation"),
        (O.CANCELLED, "timed out after 60000 ms"),
        (O.CANCELLED, None),
    ]


def test_async_response_and_numeric_string_exit_code() -> None:
    (run,) = hook_shape.runs([attachment("async_hook_response", "PostToolUse:Bash", None, exitCode="3")])
    assert (run.outcome, run.exit_code, run.tool_use_id, run.command) == (O.RAN, 3, None, None)


def test_run_message_is_cut_to_500_characters() -> None:
    (run,) = hook_shape.runs([blocking("Stop", "x" * 600)])
    assert run.message == "x" * 500


def test_lone_surrogate_is_replaced() -> None:
    """A hook that cuts its output in mid-emoji writes one, and SQLite can't store it."""
    broken = attachment("hook_non_blocking_error", "Stop", command="a\ud83d.sh", stderr="bad \ud83d")
    (run,) = hook_shape.runs([broken])
    assert (run.command, run.message) == ("a?.sh", "bad ?")
    assert only_hit(denied_call("PreToolUse:Bash hook error: [x\ud83d]: no \ud83d")).command == "x?"


def test_attachment_without_a_hook_name_is_not_a_run() -> None:
    entry = {"type": "attachment", "attachment": {"type": "hook_success", "hookEvent": "Stop"}}
    assert hook_shape.runs([entry]) == ()


# --- Hook runs from Stop summaries --------------------------------------------------------------------------------


def test_stop_summary_without_attachments() -> None:
    entries = [summary(["a.sh", "b.sh"])]
    assert outcomes(entries) == [(O.RAN, "a.sh"), (O.RAN, "b.sh")]
    assert {(r.hook_event, r.hook_name, r.duration_ms) for r in hook_shape.runs(entries)} == {("Stop", "Stop", 21)}


def test_stop_summary_adds_missing_commands() -> None:
    entries = [
        success("Stop", "a.sh"),
        success("Stop", "b.sh"),
        blocking("Stop", "Run the tests first", "tests.sh"),
        summary(["a.sh", "b.sh", "gate.sh", "tests.sh"], ["Run the tests first"], failedHookErrorIndexes=[]),
    ]
    assert outcomes(entries) == [(O.RAN, "a.sh"), (O.RAN, "b.sh"), (O.BLOCKED, "tests.sh"), (O.RAN, "gate.sh")]


def test_stop_summary_failed_error() -> None:
    entries = [summary(["a.sh"], ["exit 1: no such file"], failedHookErrorIndexes=[0])]
    assert [(r.outcome, r.message) for r in hook_shape.runs(entries)] == [
        (O.ERROR, "exit 1: no such file"),
        (O.RAN, None),
    ]


def test_stop_summary_failed_error_with_attachment() -> None:
    entries = [
        attachment("hook_non_blocking_error", "Stop", command="a.sh", exitCode=1, stderr="exit 1: no such file"),
        summary(["a.sh"], ["exit 1: no such file"], failedHookErrorIndexes=[0]),
    ]
    assert outcomes(entries) == [(O.ERROR, "a.sh")]


def test_stop_summary_block_names_its_command() -> None:
    entries = [summary(["gate.sh"], ["[gate.sh]: UNIT TESTS FAILED"], failedHookErrorIndexes=[])]
    assert outcomes(entries) == [(O.BLOCKED, "gate.sh")]


def test_stop_summary_block_reasons_per_item() -> None:
    entries = [
        blocking("Stop", "Run the tests first"),
        summary(["gate.sh"], ["Run the tests first", "Update the docs"], failedHookErrorIndexes=[]),
    ]
    blocked = [r.message for r in hook_shape.runs(entries) if r.outcome is O.BLOCKED]
    assert blocked == ["Run the tests first", "Update the docs"]


def test_stop_summary_matches_a_long_reason() -> None:
    entries = [blocking("Stop", "x" * 600), summary(["gate.sh"], ["x" * 600])]
    assert outcomes(entries) == [(O.BLOCKED, "gate.sh")]


def test_stop_summary_block() -> None:
    entries = [summary([], ["Run the tests first"], failedHookErrorIndexes=[], preventedContinuation=True)]
    assert [(r.outcome, r.message) for r in hook_shape.runs(entries)] == [
        (O.BLOCKED, "Run the tests first"),
        (O.STOPPED, None),
    ]


def test_stop_summary_does_not_repeat_a_stop() -> None:
    entries = [
        attachment("hook_stopped_continuation", "Stop", message="m"),
        summary([], preventedContinuation=True),
    ]
    assert outcomes(entries) == [(O.STOPPED, None)]


def test_stop_summary_matches_only_its_own_attachments() -> None:
    entries = [success("Stop", "a.sh", "t0"), summary(["a.sh"])]
    assert [(r.tool_use_id, r.command) for r in hook_shape.runs(entries)] == [("t0", "a.sh"), ("t1", "a.sh")]


def test_failed_index_picks_its_own_error() -> None:
    entries = [summary([], ["Run the tests first", "exit 1"], failedHookErrorIndexes=[1])]
    assert [(r.outcome, r.message) for r in hook_shape.runs(entries)] == [
        (O.BLOCKED, "Run the tests first"),
        (O.ERROR, "exit 1"),
    ]


def test_absurd_exit_code_is_dropped() -> None:
    """Python refuses to parse a digit string this long; it must not stop an index pass."""
    for absurd in ("9" * 5000, 10**20, -(10**20), True, 1.5):
        (run,) = hook_shape.runs([attachment("hook_success", "Stop", exitCode=absurd)])
        assert run.exit_code is None


def test_subagent_summary_is_subagent_stop() -> None:
    (run,) = hook_shape.runs([summary(["a.sh"], agentId="a1")])
    assert (run.hook_event, run.hook_name) == ("SubagentStop", "SubagentStop")


# --- Guardrail hits -----------------------------------------------------------------------------------------------


def test_pretooluse_block_by_text() -> None:
    text = "PreToolUse:Bash hook error: Use bm_write instead"
    assert only_hit(denied_call(text, **reject("hook", "hook", "hook:PreToolUse"))) == GuardrailHit(
        event_seq=None,
        ts=TS,
        kind=GuardrailKind.HOOK_BLOCK,
        hook_name="PreToolUse:Bash",
        command=None,
        tool="Bash",
        source=None,
        followed_by=None,
        message=text,
    )


def test_text_block_names_its_command() -> None:
    hit = only_hit(denied_call('PreToolUse:Bash hook error: [bash "guard.sh"]: Do not edit JSON config'))
    assert (hit.hook_name, hit.command) == ("PreToolUse:Bash", 'bash "guard.sh"')


def test_bracketed_message_is_not_a_command() -> None:
    text = "PreToolUse:Read hook error: [OMC READ BUDGET] Denied: `a[1]: b` is too large"
    hit = only_hit(denied_call(text, "Read"))
    assert (hit.hook_name, hit.command) == ("PreToolUse:Read", None)


def test_pretooluse_block_by_attachment() -> None:
    entries = [
        call("t1", "Read"),
        blocking("PreToolUse:Read", "Too many reads", "reads.sh"),
        user([failed("t1", "Too many reads")]),
    ]
    hit = only_hit(entries)
    assert (hit.kind, hit.hook_name, hit.command, hit.tool) == (
        GuardrailKind.HOOK_BLOCK,
        "PreToolUse:Read",
        "reads.sh",
        "Read",
    )


def test_attachment_blocks_only_its_own_call() -> None:
    entries = [
        call("t1", "Read"),
        call("t2", "Bash"),
        blocking("PreToolUse:Bash", "no", tid="t2"),
        user([failed("t1", "Exit code 1")]),
        user([failed("t2", "no")]),
    ]
    found = hook_shape.guardrails(entries, PATTERNS)
    assert [(h.tool, h.hook_name) for h in found.hits] == [("Bash", "PreToolUse:Bash")]
    assert (found.failures, found.failed_results) == ((1,), 2)


def test_mixed_entry_pairs_hits_with_events() -> None:
    content = [failed("t1", "Exit code 1"), failed("t2", "PreToolUse:Bash hook error: no")]
    found = hook_shape.guardrails([user(content), blocking("Stop", "m", tid="s1")], PATTERNS)
    assert (found.failures, found.failed_results) == ((1, None), 2)


def test_quoted_block_or_denial_is_not_a_hit() -> None:
    assert hits(denied_call("Exit code 1\nPreToolUse:Bash hook error: no")) == ()
    assert hits(denied_call(f"Exit code 1\n{USER_REJECTION}")) == ()


def test_accepted_by_a_hook_is_not_a_block() -> None:
    fields = {"permissionDecision": {"decision": "accept", "source": "hook", "reasonCode": "hook:PreToolUse"}}
    assert hits(denied_call("Exit code 1", **fields)) == ()


def test_hook_source_without_a_type_or_prefix() -> None:
    hit = only_hit(denied_call("no", **reject("hook", None, "hook:PreToolUse")))
    assert (hit.kind, hit.hook_name) == (GuardrailKind.HOOK_BLOCK, "hook:PreToolUse")


def test_permission_hook_block() -> None:
    hit = only_hit(
        denied_call("Permission to use Bash denied by plugins a, b: no", **reject("config", "hook", "hook:tool.check"))
    )
    assert (hit.kind, hit.hook_name, hit.source) == (GuardrailKind.HOOK_BLOCK, "hook:tool.check", None)


def test_hook_error_text_with_an_accept_is_a_block() -> None:
    fields = {"permissionDecision": {"decision": "accept", "source": "config"}}
    assert only_hit(denied_call("PreToolUse:Bash hook error: no", **fields)).kind is GuardrailKind.HOOK_BLOCK


def test_stop_block() -> None:
    hit = only_hit([blocking("Stop", "Run the tests first")])
    assert (hit.kind, hit.hook_name, hit.command, hit.tool, hit.message) == (
        GuardrailKind.HOOK_BLOCK,
        "Stop",
        "gate.sh",
        None,
        "Run the tests first",
    )


def test_subagent_stop_block_is_a_hit() -> None:
    assert only_hit([blocking("SubagentStop", "Finish first")]).hook_name == "SubagentStop"


def test_stop_block_in_attachment_and_summary_is_one_hit() -> None:
    entries = [
        blocking("Stop", "Run the tests first"),
        summary(["gate.sh"], ["Run the tests first"], preventedContinuation=True),
    ]
    assert len(hits(entries)) == 1


@pytest.mark.parametrize(
    ("text", "source"),
    [
        (USER_REJECTION, S.USER),
        ("Permission for this action was denied by the Claude Code auto mode classifier. Reason: x", S.CLASSIFIER),
        ("The server-side auto mode classifier gave no verdict", S.CLASSIFIER),
        ("Permission for this action has been denied. Reason: The agent is scanning", S.CLASSIFIER),
        ("Permission for this tool use was denied. The tool use was rejected", S.OTHER),
        ("Permission to use Bash has been denied. IMPORTANT: You *may*", S.OTHER),
    ],
)
def test_denial_from_text(text: str, source: DenialSource) -> None:
    hit = only_hit(denied_call(text, "Edit"))
    assert (hit.kind, hit.source, hit.hook_name, hit.tool) == (GuardrailKind.DENIED, source, None, "Edit")


@pytest.mark.parametrize("tool", ["AskUserQuestion", "ExitPlanMode"])
@pytest.mark.parametrize("fields", [reject("user_reject"), {"toolDenialKind": "user-rejected"}, {}])
def test_question_reply_not_a_denial(tool: str, fields: dict) -> None:
    assert hits(denied_call(USER_REJECTION, tool, **fields)) == ()


def test_user_reject_of_an_unknown_call_is_a_question_reply() -> None:
    """Its call isn't in the transcript, and every live `user_reject` answers a question (DOMAIN.md)."""
    assert hits([user([failed("gone", USER_REJECTION)], **reject("user_reject"))]) == ()


def test_ordinary_failure_not_a_hit() -> None:
    accepted = {"permissionDecision": {"decision": "accept", "source": "config"}}
    assert hits(denied_call("Exit code 1")) == ()
    assert hits(denied_call(f"{USER_REJECTION} (quoted)", **accepted)) == ()


def test_successful_result_not_a_hit() -> None:
    result = {"type": "tool_result", "tool_use_id": "t1", "content": USER_REJECTION}
    assert hits([call("t1"), user([result])]) == ()


def test_only_user_entries_hold_results() -> None:
    """An `api-request-blob` repeats a message the transcript already holds as a user entry."""
    blob = user([failed("t1", "PreToolUse:Bash hook error: no")]) | {"type": "api-request-blob"}
    found = hook_shape.guardrails([call("t1"), blob], PATTERNS)
    assert (found.hits, found.failed_results) == ((), 0)


def test_compaction_summary_is_not_a_result() -> None:
    assert hits([user([failed("t1", "PreToolUse:Bash hook error: no")], isCompactSummary=True)]) == ()


def test_result_beside_text_is_not_a_hit() -> None:
    content = [{"type": "text", "text": "see"}, failed("t1", "PreToolUse:Bash hook error: no")]
    assert hits([call("t1"), user(content)]) == ()


def test_message_is_cut_to_500_characters() -> None:
    assert only_hit(denied_call("PreToolUse:Bash hook error: " + "x" * 600)).message == (
        "PreToolUse:Bash hook error: " + "x" * 472
    )


# --- Denial sources -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("fields", "source"),
    [
        (reject("user_reject"), S.USER),
        (reject("config", "classifier"), S.CLASSIFIER),
        (reject("config", None, "classifier:auto-mode"), S.CLASSIFIER),
        (reject("config", "subcommandResults", "rule:localSettings"), S.RULE),
        (reject("config", None, "bashMiss:too-complex"), S.UNAPPROVED),
        (reject("config", None, "subcommands:bashMiss:no-rule-match"), S.UNAPPROVED),
        (reject("config", "safetyCheck", "safetyCheck"), S.SAFETY),
        (reject("config", "mode"), S.MODE),
        (reject("config", None, "mode:plan"), S.MODE),
        (reject("config", "asyncAgent"), S.OTHER),
        (reject("config", None, "rule:userSettings") | {"toolDenialKind": "permission-rule"}, S.RULE),
    ],
)
def test_denial_sources(fields: dict, source: DenialSource) -> None:
    hit = only_hit(denied_call("no", "Edit", **fields))
    assert (hit.kind, hit.source) == (GuardrailKind.DENIED, source)


@pytest.mark.parametrize(
    ("kind", "source"),
    [
        ("user-rejected", S.USER),
        ("automode-blocked", S.CLASSIFIER),
        ("automode-unavailable", S.CLASSIFIER),
        ("permission-rule", S.OTHER),
    ],
)
def test_denial_kind_without_decision(kind: str, source: DenialSource) -> None:
    assert only_hit(denied_call("no such phrase", "Write", toolDenialKind=kind)).source is source


# --- What came after a hit ----------------------------------------------------------------------------------------

BLOCK = "PreToolUse:Bash hook error: no"
INTERRUPT = [{"type": "text", "text": "[Request interrupted by user]"}]
TOOL_INTERRUPT = [{"type": "text", "text": "[Request interrupted by user for tool use]"}]


def followed(*after: dict, before: list[dict] | None = None) -> FollowedBy | None:
    return hits([*(before or denied_call(BLOCK)), *after])[0].followed_by


def test_block_then_interrupt() -> None:
    assert followed(user(INTERRUPT)) is FollowedBy.INTERRUPT


def test_block_then_correction() -> None:
    assert followed(user("no, that's wrong, use the other path")) is FollowedBy.CORRECTION
    assert followed(user("No, That\u2019s wrong")) is FollowedBy.CORRECTION


def test_block_then_another_prompt() -> None:
    assert followed(user("thanks, go on"), user("that's wrong")) is None
    assert followed(user("<command-name>/clear</command-name>"), user(INTERRUPT)) is None


def test_block_then_tool_call() -> None:
    assert followed(call("t2"), user(INTERRUPT)) is None


def test_parallel_call_of_the_same_message_is_not_moving_on() -> None:
    """One message's calls can be logged around the first one's result (its later call was already made)."""
    sibling = call("t2")
    sibling["message"]["id"] = "m-t1"
    done = user([{"type": "tool_result", "tool_use_id": "t2", "content": "ok"}])
    assert followed(sibling, done, user(INTERRUPT)) is FollowedBy.INTERRUPT


def test_block_then_text_and_harness_noise() -> None:
    reply = {"type": "assistant", "message": {"content": [{"type": "text", "text": "I'll stop."}]}}
    noise = user("<local-command-stdout>ok</local-command-stdout>")
    assert followed(reply, noise, user("revert that")) is FollowedBy.CORRECTION


def test_hook_feedback_is_passed_over() -> None:
    feedback = user("Stop hook feedback:\nthat's wrong", isMeta=True, hookText="that's wrong")
    assert followed(feedback, user(INTERRUPT), before=[blocking("Stop", "Run the tests")]) is FollowedBy.INTERRUPT
    assert followed(feedback, before=[blocking("Stop", "Run the tests")]) is None


def test_user_rejection_reply_is_a_correction() -> None:
    reply = f"{USER_REJECTION} To tell you how to proceed, the user said:\nthat's wrong, keep the old name"
    assert followed(user(TOOL_INTERRUPT), before=denied_call(reply, "Edit")) is FollowedBy.CORRECTION


def test_only_a_users_rejection_holds_a_reply() -> None:
    """A hook's own message can contain the phrase; it isn't the user's."""
    assert followed(before=denied_call(f"{BLOCK}. Yesterday the user said: that's wrong")) is None


def test_user_rejection_skips_its_own_marker_once() -> None:
    before = denied_call(USER_REJECTION, "Edit")
    assert followed(user(TOOL_INTERRUPT), before=before) is None
    assert followed(user(TOOL_INTERRUPT), user("revert that"), before=before) is FollowedBy.CORRECTION
    assert followed(user(TOOL_INTERRUPT), user(INTERRUPT), before=before) is FollowedBy.INTERRUPT


def test_tool_interrupt_after_a_hook_block_counts() -> None:
    assert followed(user(TOOL_INTERRUPT)) is FollowedBy.INTERRUPT


# --- The boundary -------------------------------------------------------------------------------------------------


def test_malformed_entries_are_ignored() -> None:
    entries: list[dict] = [
        {"type": "attachment"},
        {"type": "attachment", "attachment": "x"},
        blocking("Stop", "m")
        | {"attachment": {"type": "hook_blocking_error", "hookName": "Stop", "hookEvent": "Stop"}},
        summary([]) | {"hookInfos": None, "hookErrors": "x", "failedHookErrorIndexes": None},
        {"type": "user"},
        {"type": "assistant", "message": {"content": "x"}},
        user([failed("t9", "Exit code 1")], permissionDecision="reject"),
    ]
    assert outcomes(entries) == [(O.BLOCKED, None)]
    assert [h.message for h in hits(entries)] == [None]


def test_hook_shape_imports_only_records_text_and_stdlib() -> None:
    tree = ast.parse(Path(hook_shape.__file__).read_text())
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
