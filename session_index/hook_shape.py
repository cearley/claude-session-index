"""The hook pure pass (A4 D2-D5): a transcript's hook runs, and its guardrail hits, the tool calls and turn ends a
hook blocked and the calls a permission check denied, with what the user did next.

Part of the parsing boundary with `parsing.py`, `format_shape.py`, `subagent_shape.py` and `footprint_shape.py`
(DOMAIN.md invariant 4): pure, entries in, records out, no DB, config or filesystem. It imports only `records`,
`text` and the stdlib. What the transcript records of hooks is in DOMAIN.md, "What hooks and permission checks leave
behind (A4)".
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import cast

try:
    from . import text
    from .records import (
        API_ERROR_NAME,
        DenialSource,
        Event,
        EventKind,
        FollowedBy,
        GuardrailHit,
        GuardrailKind,
        Guardrails,
        HookOutcome,
        HookRun,
    )
except ImportError:
    import text
    from records import (
        API_ERROR_NAME,
        DenialSource,
        Event,
        EventKind,
        FollowedBy,
        GuardrailHit,
        GuardrailKind,
        Guardrails,
        HookOutcome,
        HookRun,
    )

MESSAGE_CHARS = 500
INT_DIGITS = 18  # what fits an SQLite integer; Python itself refuses to parse very long digit strings
STOP, SUBAGENT_STOP = "Stop", "SubagentStop"
QUESTION_TOOLS = ("AskUserQuestion", "ExitPlanMode")  # a user "rejection" of these is an answer (DOMAIN.md)

_Entry = Mapping[str, object]
_OUTCOMES = {
    "hook_success": HookOutcome.RAN,
    "async_hook_response": HookOutcome.RAN,
    "hook_additional_context": HookOutcome.CONTEXT,
    "hook_system_message": HookOutcome.MESSAGE,
    "hook_blocking_error": HookOutcome.BLOCKED,
    "hook_non_blocking_error": HookOutcome.ERROR,
    "hook_cancelled": HookOutcome.CANCELLED,
    "hook_stopped_continuation": HookOutcome.STOPPED,
}
# The attachment field that explains an outcome; `blocked` and `cancelled` have their own rules.
_MESSAGE_FIELDS = {HookOutcome.ERROR: "stderr", HookOutcome.MESSAGE: "content", HookOutcome.STOPPED: "message"}
# A command in brackets counts only when `]: ` closes the first bracket, so a message's own tag isn't read as one.
_COMMAND = r"\[([^\]\n]+)\]: "
_COMMAND_RE = re.compile(_COMMAND)
_HOOK_ERROR_RE = re.compile(rf"(\w+:\S+) hook error: (?:{_COMMAND})?")
# For transcripts that say nothing else about a denial (before 2.1.322).
_PHRASES = (
    (re.compile(r"The user doesn't want to proceed with this tool use"), DenialSource.USER),
    (
        re.compile(r"Permission for this action was denied by the Claude Code auto mode classifier"),
        DenialSource.CLASSIFIER,
    ),
    (re.compile(r"The server-side auto mode classifier"), DenialSource.CLASSIFIER),
    (re.compile(r"Permission for this action has been denied\. Reason: "), DenialSource.CLASSIFIER),
    (re.compile(r"Permission for this tool use was denied"), DenialSource.OTHER),
    (re.compile(r"Permission to use .* has been denied", re.DOTALL), DenialSource.OTHER),
)
# A reject's `reasonType`, or its `reasonCode` up to the first colon, in the order they're tried.
_REASONS = (
    ("classifier", DenialSource.CLASSIFIER),
    ("rule", DenialSource.RULE),
    ("bashMiss", DenialSource.UNAPPROVED),
    ("subcommands", DenialSource.UNAPPROVED),
    ("safetyCheck", DenialSource.SAFETY),
    ("mode", DenialSource.MODE),
)
_USER_REPLY = "the user said:"
_TOOL_INTERRUPT_END = "for tool use]"  # Claude Code writes this marker with every rejection


@dataclass(frozen=True, slots=True)
class _Found:
    """A hit with the entry it is in, its index among the failed results, the message that made its call, and the
    user's reply its text holds."""

    entry: int
    hit: GuardrailHit
    failure: int | None = None
    message_id: str | None = None
    reply: str = ""


def _obj(value: object) -> Mapping[str, object]:
    return cast("Mapping[str, object]", value) if isinstance(value, dict) else {}


def _list(value: object) -> list[object]:
    return cast("list[object]", value) if isinstance(value, list) else []


def _storable(value: str) -> str:
    """`value` with any lone surrogate (output cut in mid-emoji) replaced: SQLite can't store one."""
    return value if value.isascii() else value.encode("utf-8", "replace").decode("utf-8")


def _str(value: object) -> str | None:
    return _storable(value) if isinstance(value, str) and value else None


def _int(value: object) -> int | None:
    if isinstance(value, str) and value.isdecimal() and len(value) <= INT_DIGITS:
        return int(value)
    if not isinstance(value, int) or isinstance(value, bool):
        return None
    return value if abs(value) < 10**INT_DIGITS else None


def _cut(message: str | None) -> str | None:
    return message[:MESSAGE_CHARS] if message else None


def _content(entry: _Entry) -> object:
    return _obj(entry.get("message")).get("content")


# --- Hook runs ----------------------------------------------------------------------------------------------------


def _attachment_run(entry: _Entry) -> HookRun | None:
    if entry.get("type") != "attachment":
        return None
    body = _obj(entry.get("attachment"))
    outcome = _OUTCOMES.get(_str(body.get("type")) or "")
    event, name = _str(body.get("hookEvent")), _str(body.get("hookName"))
    if outcome is None or event is None or name is None:
        return None
    command = _str(body.get("command"))
    message = _str(body.get(_MESSAGE_FIELDS.get(outcome, "")))
    if outcome is HookOutcome.BLOCKED:
        error = _obj(body.get("blockingError"))
        command, message = _str(error.get("command")), _str(error.get("blockingError"))
    elif outcome is HookOutcome.CANCELLED and body.get("timedOut") is True:
        message = f"timed out after {_int(body.get('timeoutMs'))} ms"
    return HookRun(
        ts=_str(entry.get("timestamp")),
        hook_event=event,
        hook_name=name,
        tool_use_id=_str(body.get("toolUseID")),
        outcome=outcome,
        command=command,
        exit_code=_int(body.get("exitCode")),
        duration_ms=_int(body.get("durationMs")),
        message=_cut(message),
    )


def _summary_reasons(entry: _Entry, attached: Sequence[HookRun], base: HookRun) -> list[HookRun]:
    """A summary's failures and block reasons whose text no attachment run has."""
    known = {(r.outcome, r.message) for r in attached}
    failed = _list(entry.get("failedHookErrorIndexes"))
    added: list[HookRun] = []
    for index, item in enumerate(_list(entry.get("hookErrors"))):
        reason = _str(item)
        outcome = HookOutcome.ERROR if index in failed else HookOutcome.BLOCKED
        if reason is None or (outcome, _cut(reason)) in known:
            continue
        named = _COMMAND_RE.match(reason) if outcome is HookOutcome.BLOCKED else None
        added.append(replace(base, outcome=outcome, command=named.group(1) if named else None, message=_cut(reason)))
    return added


def _summary_runs(entry: _Entry, attached: Sequence[HookRun]) -> list[HookRun]:
    """What a `stop_hook_summary` records that `attached`, the attachment runs of its `toolUseID`, don't: failures and
    block reasons by their text, then the listed hooks by command, then a stop."""
    event = SUBAGENT_STOP if entry.get("agentId") else STOP
    base = HookRun(
        ts=_str(entry.get("timestamp")),
        hook_event=event,
        hook_name=event,
        tool_use_id=_str(entry.get("toolUseID")),
        outcome=HookOutcome.RAN,
        command=None,
        exit_code=None,
        duration_ms=None,
        message=None,
    )
    added = _summary_reasons(entry, attached, base)
    commands = {r.command for r in (*attached, *added)}
    for info in map(_obj, _list(entry.get("hookInfos"))):
        command = _str(info.get("command"))
        if command is not None and command not in commands:
            added.append(replace(base, command=command, duration_ms=_int(info.get("durationMs"))))
    if entry.get("preventedContinuation") is True and all(r.outcome is not HookOutcome.STOPPED for r in attached):
        added.append(replace(base, outcome=HookOutcome.STOPPED))
    return added


def _runs_by_entry(entries: Sequence[_Entry]) -> Iterator[list[HookRun]]:
    """Each entry's hook runs. Stop attachments come before their summary (DOMAIN.md), so one pass is enough."""
    attached: dict[str, list[HookRun]] = {}
    for entry in entries:
        run = _attachment_run(entry)
        if run is not None:
            attached.setdefault(run.tool_use_id or "", []).append(run)
            yield [run]
        elif entry.get("subtype") == "stop_hook_summary":
            tool_use_id = _str(entry.get("toolUseID"))
            yield _summary_runs(entry, attached.get(tool_use_id, []) if tool_use_id else [])
        else:
            yield []


def runs(entries: Sequence[_Entry]) -> tuple[HookRun, ...]:
    """Every hook run the transcript records, in transcript order."""
    return tuple(run for entry_runs in _runs_by_entry(entries) for run in entry_runs)


# --- Guardrail hits -----------------------------------------------------------------------------------------------


def failed_results(entry: _Entry) -> list[Mapping[str, object]]:
    """A user entry's failed `tool_result` blocks, in order: the ones the event log has an `error` event for.
    `parsing.py` logs those from this function, so the hits can be matched to them by position."""
    content = _content(entry)
    if entry.get("type") != "user" or entry.get("isCompactSummary") or not text.is_tool_result_only(content):
        return []
    return [block for block in map(_obj, _list(content)) if block.get("is_error") is True]


def _decision_source(decision: Mapping[str, object]) -> DenialSource:
    if decision.get("source") == "user_reject":
        return DenialSource.USER
    reasons = (decision.get("reasonType"), (_str(decision.get("reasonCode")) or "").partition(":")[0])
    return next((source for reason, source in _REASONS if reason in reasons), DenialSource.OTHER)


def _denial_source(entry: _Entry, raw: str) -> DenialSource | None:
    """Who denied a failed result, from its `permissionDecision`, else its `toolDenialKind`, else its text; None when
    nothing says it was denied."""
    decision = _obj(entry.get("permissionDecision"))
    if decision:
        return _decision_source(decision) if decision.get("decision") == "reject" else None
    kind = _str(entry.get("toolDenialKind"))
    if kind is None:
        return next((source for phrase, source in _PHRASES if phrase.match(raw)), None)
    if kind == "user-rejected":
        return DenialSource.USER
    return DenialSource.CLASSIFIER if kind.startswith("automode-") else DenialSource.OTHER


def _hook_block(entry: _Entry, raw: str, blocking: HookRun | None) -> tuple[str, str | None] | None:
    """The hook name and command that blocked a failed result, or None when no hook did."""
    if blocking is not None:
        return blocking.hook_name, blocking.command
    named = _HOOK_ERROR_RE.match(raw)
    if named is not None:
        return named.group(1), named.group(2)
    decision = _obj(entry.get("permissionDecision"))
    if decision.get("decision") == "reject" and "hook" in (decision.get("source"), decision.get("reasonType")):
        return _str(decision.get("reasonCode")) or "hook", None
    return None


def _answers_a_question(entry: _Entry, tool: str | None) -> bool:
    """A user "rejection" that is a reply. With the call missing, a `user_reject` still is: no live one refuses a
    tool call (DOMAIN.md)."""
    if tool is None:
        return _obj(entry.get("permissionDecision")).get("source") == "user_reject"
    return tool in QUESTION_TOOLS


def block_reason(message: str) -> str:
    """A block's message without the hook name and command it starts with, which the hit has in its own fields."""
    named = _HOOK_ERROR_RE.match(message)
    return message[named.end() :] if named else message


def _result_hit(entry: _Entry, raw: str, tool: str | None, blocking: HookRun | None) -> GuardrailHit | None:
    hit = GuardrailHit(
        event_seq=None,
        ts=_str(entry.get("timestamp")),
        kind=GuardrailKind.HOOK_BLOCK,
        hook_name=None,
        command=None,
        tool=tool,
        source=None,
        followed_by=None,
        message=_cut(raw),
    )
    block = _hook_block(entry, raw, blocking)
    if block is not None:
        return replace(hit, hook_name=block[0], command=block[1])
    source = _denial_source(entry, raw)
    if source is None or (source is DenialSource.USER and _answers_a_question(entry, tool)):
        return None
    return replace(hit, kind=GuardrailKind.DENIED, source=source)


def _stop_hit(run: HookRun) -> GuardrailHit:
    return GuardrailHit(
        event_seq=None,
        ts=run.ts,
        kind=GuardrailKind.HOOK_BLOCK,
        hook_name=run.hook_name,
        command=run.command,
        tool=None,
        source=None,
        followed_by=None,
        message=run.message,
    )


def _message_id(entry: _Entry) -> str | None:
    return _str(_obj(entry.get("message")).get("id"))


def _tool_calls(entry: _Entry) -> dict[str, str]:
    """The entry's tool calls: each one's tool, by its id."""
    if entry.get("type") != "assistant":
        return {}
    calls = [b for b in map(_obj, _list(_content(entry))) if b.get("type") == "tool_use"]
    return {str(b.get("id")): _str(b.get("name")) or "" for b in calls}


def _find(entries: Sequence[_Entry]) -> tuple[list[_Found], int]:
    """Every hit in transcript order, and the number of failed results."""
    found: list[_Found] = []
    tools: dict[str, str] = {}
    messages: dict[str, str | None] = {}
    blocking: dict[str, HookRun] = {}
    failures = 0
    for index, (entry, entry_runs) in enumerate(zip(entries, _runs_by_entry(entries), strict=True)):
        calls = _tool_calls(entry)
        tools.update(calls)
        messages.update(dict.fromkeys(calls, _message_id(entry)))
        for run in (r for r in entry_runs if r.outcome is HookOutcome.BLOCKED):
            if run.hook_event in (STOP, SUBAGENT_STOP):
                found.append(_Found(index, _stop_hit(run)))
            elif run.tool_use_id is not None:
                blocking[run.tool_use_id] = run
        for block in failed_results(entry):
            raw = _storable(text.extract_text_from_content(block.get("content", "")))
            tool_use_id = str(block.get("tool_use_id"))
            hit = _result_hit(entry, raw, tools.get(tool_use_id), blocking.get(tool_use_id))
            if hit is not None:
                reply = raw.partition(_USER_REPLY)[2]
                found.append(_Found(index, hit, failures, messages.get(tool_use_id), reply))
            failures += 1
    return found, failures


def _user_act(entry: _Entry, patterns: list[str]) -> tuple[FollowedBy | None] | None:
    """What a user entry does about a hit before it, in a 1-tuple; None when the user didn't write it (meta entries,
    tool results and harness noise)."""
    if entry.get("type") != "user" or entry.get("isMeta"):
        return None
    classified = text.classify_user_entry(cast("dict[str, object]", entry))
    if classified.kind is text.EntryKind.INTERRUPT:
        return (FollowedBy.INTERRUPT,)
    if classified.kind is text.EntryKind.REAL:
        return (FollowedBy.CORRECTION if text.is_correction(classified.text, patterns) else None,)
    return (None,) if classified.kind is text.EntryKind.SLASH_COMMAND else None


def _followed_by(entries: Sequence[_Entry], found: _Found, patterns: list[str]) -> FollowedBy | None:
    """What the user did after a hit, before the next tool call (D4). A parallel call of the blocked call's own message
    can be logged after its result, and isn't the agent moving on."""
    own_marker = found.hit.source is DenialSource.USER
    if own_marker and text.is_correction(found.reply, patterns):
        return FollowedBy.CORRECTION
    for index in range(found.entry + 1, len(entries)):
        entry = entries[index]
        if _tool_calls(entry) and (found.message_id is None or _message_id(entry) != found.message_id):
            return None
        act = _user_act(entry, patterns)
        if act is None:
            continue
        marker = text.extract_text_from_content(_content(entry)).rstrip().endswith(_TOOL_INTERRUPT_END)
        if not (own_marker and act[0] is FollowedBy.INTERRUPT and marker):
            return act[0]
        own_marker = False
    return None


def guardrails(entries: Sequence[_Entry], correction_patterns: Sequence[str]) -> Guardrails:
    """Every hook block and permission denial, with what the user did next."""
    patterns = [text.normalize_for_match(p) for p in correction_patterns]
    found, failures = _find(entries)
    return Guardrails(
        hits=tuple(replace(f.hit, followed_by=_followed_by(entries, f, patterns)) for f in found),
        failures=tuple(f.failure for f in found),
        failed_results=failures,
    )


def relabel(events: Sequence[Event], found: Guardrails) -> tuple[tuple[Event, ...], tuple[GuardrailHit, ...]] | None:
    """The event log with each hit result's `error` event made a `hook_block` or `denied` one, and the hits with their
    `event_seq` (D2); None when the log doesn't have one `error` event per failed result, so they can't be matched."""
    failures = [i for i, e in enumerate(events) if e.kind is EventKind.ERROR and e.name != API_ERROR_NAME]
    if len(failures) != found.failed_results:
        return None
    log, hits = list(events), list(found.hits)
    for position, failure in enumerate(found.failures):
        if failure is None:
            continue
        hit, index = hits[position], failures[failure]
        name = hit.hook_name if hit.kind is GuardrailKind.HOOK_BLOCK else hit.tool
        log[index] = replace(log[index], kind=EventKind(hit.kind.value), name=name)
        hits[position] = replace(hit, event_seq=log[index].seq)
    return tuple(log), tuple(hits)
