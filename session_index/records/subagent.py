"""Records for subagent transcripts (A2): the parent's calls that start them, their metadata, a parsed child, and
the reference a search hit carries to one."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from .base import TextEnum

if TYPE_CHECKING:  # transcript.py imports AgentCall from here at run time
    from .transcript import Snapshots


class AgentEnd(TextEnum):
    """How a child ended (`session_subagents.ended`), stored as its value."""

    FINISHED = "finished"
    FAILED = "failed"
    STOPPED = "stopped"
    NOT_OBSERVED = "not observed"
    UNREADABLE = "unreadable"


@dataclass(frozen=True, slots=True, kw_only=True)
class AgentCall:
    """One `Agent` (or older `Task`) or `Skill` call in a parent transcript, joined to its tool result.

    `agent_id` is the result's `toolUseResult.agentId`, None when the result names none (an error result, an
    ordinary skill, or no result yet). `completed` means the result reports the agent's work, not just its
    launch (`async_launched`, `teammate_spawned`, a background fork)."""

    tool_use_id: str
    agent_id: str | None
    agent_type: str  # `subagent_type` (else `general-purpose`), or `skill:<skill>` for a Skill call
    description: str | None  # the Agent call's `description`, or the Skill call's `args`
    is_error: bool
    completed: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class AgentMeta:
    """The fields read from `agent-<id>.meta.json`, each None (or False) when absent or of another type."""

    agent_type: str | None
    description: str | None
    tool_use_id: str | None
    finished: bool
    stopped_by_user: bool
    parent_agent_id: str | None
    team_name: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class ParsedChild:
    """One child's `session_subagents` row, plus its per-session-table facts (None when it couldn't be read)."""

    agent_key: str  # `<session_id>/<agent_id>`, the owner key its facts are stored under
    session_id: str
    agent_id: str
    parent_agent_id: str | None
    agent_type: str | None
    team_name: str | None
    description: str | None
    prompt: str | None
    start_time: str | None
    end_time: str | None
    active_minutes: int
    interrupts: int
    tool_errors: int
    ask_user_questions: int
    ended: AgentEnd
    model: str | None
    cc_version: str | None
    file_path: str
    file_size: int
    mtime_ns: int
    file_hash: str | None  # None exactly when `snapshots` is (an unreadable child)
    parser_version: int
    snapshots: Snapshots | None


@dataclass(frozen=True, slots=True, kw_only=True)
class ChildBatch:
    """A session's children as one parse read them, before the session's upsert writes them (D4), and how many
    child files couldn't be read (the pass counts them as errors)."""

    children: tuple[ParsedChild, ...]
    errors: int


@dataclass(frozen=True, slots=True, kw_only=True)
class StoredChild:
    """One `SubagentSQL.stored_children` row: what the due check compares a child file against."""

    agent_id: str
    file_path: str
    file_size: int | None
    mtime_ns: int | None
    parser_version: int | None


@dataclass(frozen=True, slots=True, kw_only=True)
class AgentRef:
    """The child a search hit's best match came from."""

    agent_id: str
    agent_type: str | None
    description: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class ChildRow:
    """One `SubagentSQL.children_of` row: a child of one session, for the `sessions agents` tree."""

    agent_id: str
    parent_agent_id: str | None
    agent_type: str | None
    team_name: str | None
    description: str | None
    prompt: str | None
    start_time: str | None
    active_minutes: int
    ended: str  # an `AgentEnd` value as SQLite returns it; convert with `AgentEnd(row.ended)` before branching
    tool_calls: int
    tokens: int
