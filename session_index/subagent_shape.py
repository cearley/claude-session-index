"""The subagent pure pass (A2 D2): which parent calls started children, what a child's metadata says, which call
belongs to which child, the child's task prompt, and how it ended.

Part of the parsing boundary with `parsing.py` and `format_shape.py` (DOMAIN.md invariant 4): pure, entries and
parsed JSON in, records out, no DB, config or filesystem. `subagent_index` (A2 group 2) reads the files and calls
it. It imports only `records`, `text` and the stdlib.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import cast

try:
    from . import text
    from .records import AgentCall, AgentEnd, AgentMeta
except ImportError:
    import text
    from records import AgentCall, AgentEnd, AgentMeta

PROMPT_CHARS = 300
AGENT_TOOLS = ("Agent", "Task")  # `Task` is the tool's older name (DOMAIN.md, Agent); parsing.py has the same pair
DEFAULT_AGENT_TYPE = "general-purpose"  # as parsing.py records a call with no `subagent_type`; change both together
# A result with one of these statuses says the agent started, not that it finished (A2 task 1.4).
LAUNCH_STATUSES = ("async_launched", "teammate_spawned")

_Entry = Mapping[str, object]
# (is_error, the entry's toolUseResult object or None, whether that outcome is known: False when the entry held
# several results, so it can't be credited to one call)
_Result = tuple[bool, Mapping[str, object] | None, bool]
_TEAMMATE_RE = re.compile(r"^<teammate-message\b[^>]*>(.*?)</teammate-message>$", re.DOTALL)


def _obj(value: object) -> Mapping[str, object] | None:
    return cast("Mapping[str, object]", value) if isinstance(value, dict) else None


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _blocks(entry: _Entry) -> list[Mapping[str, object]]:
    message = _obj(entry.get("message"))
    content = message.get("content") if message is not None else None
    if not isinstance(content, list):
        return []
    return [b for b in (_obj(item) for item in cast("list[object]", content)) if b is not None]


def _started(block: Mapping[str, object]) -> tuple[str, str | None] | None:
    """The agent type and description of a call that can start a child, or None for any other block."""
    if block.get("type") != "tool_use":
        return None
    name = block.get("name")
    inp = _obj(block.get("input")) or {}
    if name in AGENT_TOOLS:
        return _text(inp.get("subagent_type")) or DEFAULT_AGENT_TYPE, _text(inp.get("description"))
    skill = _text(inp.get("skill")) if name == "Skill" else None
    return (f"skill:{skill}", _text(inp.get("args"))) if skill is not None else None


def _record_results(entry: _Entry, results: dict[str, _Result]) -> None:
    """Each tool result's error flag, with the entry's `toolUseResult` when it is the entry's only result (so
    the outcome can't be credited to the wrong call). A repeated result keeps the first."""
    blocks = [b for b in _blocks(entry) if b.get("type") == "tool_result"]
    known = len(blocks) == 1
    outcome = _obj(entry.get("toolUseResult")) if known else None
    for block in blocks:
        tool_use_id = _text(block.get("tool_use_id"))
        if tool_use_id is not None:
            results.setdefault(tool_use_id, (block.get("is_error") is True, outcome, known))


def _launched(outcome: Mapping[str, object] | None) -> bool:
    return outcome is not None and (outcome.get("status") in LAUNCH_STATUSES or outcome.get("background") is True)


def _call(tool_use_id: str, started: tuple[str, str | None], result: _Result | None) -> AgentCall:
    agent_type, description = started
    is_error, outcome, known = result if result is not None else (False, None, False)
    return AgentCall(
        tool_use_id=tool_use_id,
        agent_id=_text(outcome.get("agentId")) if outcome is not None else None,
        agent_type=agent_type,
        description=description,
        is_error=is_error,
        completed=known and not is_error and not _launched(outcome),
    )


def agent_calls(entries: Sequence[_Entry]) -> tuple[AgentCall, ...]:
    """Every `Agent`, `Task` or `Skill` call in a parent's entries, in order, joined to its result (the same
    `tool_use_id`). A call repeated by a streamed chunk is counted once."""
    started: dict[str, tuple[str, str | None]] = {}
    results: dict[str, _Result] = {}
    for entry in entries:
        if entry.get("type") == "user":
            _record_results(entry, results)
            continue
        if entry.get("type") != "assistant":
            continue
        for block in _blocks(entry):
            fields = _started(block)
            tool_use_id = _text(block.get("id"))
            if fields is not None and tool_use_id is not None:
                started.setdefault(tool_use_id, fields)
    return tuple(_call(tid, fields, results.get(tid)) for tid, fields in started.items())


def meta_from(obj: object) -> AgentMeta | None:
    """The fields of a parsed `agent-<id>.meta.json`, or None when it isn't a JSON object. A field of another
    type counts as absent."""
    meta = _obj(obj)
    if meta is None:
        return None
    return AgentMeta(
        agent_type=_text(meta.get("agentType")),
        description=_text(meta.get("description")),
        tool_use_id=_text(meta.get("toolUseId")),
        finished=meta.get("finished") is True,
        stopped_by_user=meta.get("stoppedByUser") is True,
        parent_agent_id=_text(meta.get("parentAgentId")),
        team_name=_text(meta.get("teamName")),
    )


def find_call(calls: Sequence[AgentCall], agent_id: str, meta: AgentMeta | None) -> AgentCall | None:
    """The parent call that started a child: the one whose result names its agent id, else the one its
    metadata's `toolUseId` names, else None."""
    by_agent = next((c for c in calls if c.agent_id == agent_id), None)
    if by_agent is not None or meta is None or meta.tool_use_id is None:
        return by_agent
    return next((c for c in calls if c.tool_use_id == meta.tool_use_id), None)


def described(meta: AgentMeta | None, call: AgentCall | None) -> tuple[str | None, str | None]:
    """A child's agent type and task description: each from its metadata when it has one, else from the call."""
    agent_type = meta.agent_type if meta is not None else None
    description = meta.description if meta is not None else None
    if call is not None:
        agent_type = agent_type or call.agent_type
        description = description or call.description
    return agent_type, description


def how_it_ended(meta: AgentMeta | None, call: AgentCall | None) -> AgentEnd:
    """Stopped by the user, else failed (an error result), else finished (the metadata says so, or a result
    reports the work), else not observed."""
    if meta is not None and meta.stopped_by_user:
        return AgentEnd.STOPPED
    if call is not None and call.is_error:
        return AgentEnd.FAILED
    if (meta is not None and meta.finished) or (call is not None and call.completed):
        return AgentEnd.FINISHED
    return AgentEnd.NOT_OBSERVED


def child_prompt(entries: Sequence[_Entry]) -> str | None:
    """The cleaned text of the first `user` entry (not necessarily the first entry), a teammate's message tag
    removed, cut to 300 characters; None when there is none or it holds no real text."""
    first = next((e for e in entries if e.get("type") == "user"), None)
    cleaned = text.clean_user_text(dict(first)) if first is not None else None
    if cleaned:
        # A teammate's prompt comes wrapped in its lead's message tag; keep what's inside.
        teammate = _TEAMMATE_RE.match(cleaned)
        cleaned = teammate.group(1).strip() if teammate else cleaned
    return cleaned[:PROMPT_CHARS] if cleaned else None
