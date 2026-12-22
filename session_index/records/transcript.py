"""Records for parsing.py: one transcript's facts, as `scan_transcript` returns them (D8)."""

from __future__ import annotations

from dataclasses import dataclass

from .base import TextEnum
from .footprint import Footprint
from .format import FormatSighting
from .hooks import GuardrailHit, HookRun
from .subagent import AgentCall


@dataclass(frozen=True, slots=True, kw_only=True)
class ModelUsage:
    """One model's message count and token usage in a session (a `session_models` row), streamed
    duplicate chunks counted once."""

    model: str
    messages: int
    input_tokens: int
    output_tokens: int
    cache_creation_input_tokens: int
    cache_read_input_tokens: int


@dataclass(frozen=True, slots=True, kw_only=True)
class FileTouch:
    """One (path, op) a session's tool calls touched (a `session_files` row)."""

    path: str
    rel_path: str | None  # relative to the session's cwd, None when outside it or there is no cwd
    op: str  # the tool: Read, Edit, Write, MultiEdit or NotebookEdit
    count: int
    first_ts: str | None
    last_ts: str | None


API_ERROR_NAME = "api_error"  # the name of an `error` event for an API-error reply, not a failed tool result


class EventKind(TextEnum):
    """The kind of one `session_events` row; stored as its value."""

    TOOL = "tool"
    AGENT = "agent"
    SKILL = "skill"
    USER = "user"
    SLASH = "slash"
    INTERRUPT = "interrupt"
    ERROR = "error"
    COMPACT = "compact"
    HOOK_BLOCK = "hook_block"  # a failed tool result a hook blocked (A4)
    DENIED = "denied"  # a failed tool result a permission check denied (A4)


@dataclass(frozen=True, slots=True, kw_only=True)
class Event:
    """One ordered event (a `session_events` row). `seq` is its position in the transcript's event
    stream: timestamps tie, `seq` never does."""

    seq: int
    ts: str | None
    kind: EventKind
    name: str | None  # tool/agent/skill/slash name, compaction trigger, blocking hook, or failing tool; None if none
    detail: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class TranscriptFacts:
    """Everything `indexer.py` needs about one session, derived purely from
    its transcript -- no config, no DB shape."""

    user_prompts: tuple[str, ...]
    assistant_texts: tuple[str, ...]
    summaries: tuple[str, ...]
    tools: dict[str, int]
    agents: dict[str, int]
    skills: dict[tuple[str, str], int]
    models: tuple[ModelUsage, ...]
    model: str | None
    files: tuple[FileTouch, ...]
    events: tuple[Event, ...]
    activity_by_day: dict[str, int]
    active_minutes: int
    active_days: int
    real_user_turns: int
    message_count: int
    start_time: str | None
    end_time: str | None
    duration_minutes: int | None
    has_compaction: bool
    compaction_count: int
    title: str | None
    title_display: str | None
    tags: str | None
    cwd: str | None
    git_branch: str | None
    cc_version: str | None
    entrypoint: str | None
    interrupts: int
    tool_errors: int
    ask_user_questions: int
    corrections: int


@dataclass(frozen=True, slots=True, kw_only=True)
class SummaryTopic:
    """A compaction summary's topic, added to the timeline if it isn't there yet (a `session_topics` row)."""

    topic: str
    source: str
    captured_at: str
    exchange_number: int | None


@dataclass(frozen=True, slots=True, kw_only=True)
class Snapshots:
    """One transcript's per-session-table rows, written under one owner key: a session id, or a subagent's child
    key (A2 D1, D3). `index_writers.write_snapshots` writes them."""

    tools: dict[str, int]
    agents: dict[str, int]
    skills: dict[tuple[str, str], int]
    models: tuple[ModelUsage, ...]
    fts_content: str
    fts_assistant_content: str
    fts_summary_content: str
    files: tuple[FileTouch, ...]
    events: tuple[Event, ...]
    activity_by_day: dict[str, int]
    sightings: tuple[FormatSighting, ...]
    footprint: Footprint
    hooks: tuple[HookRun, ...]
    guardrails: tuple[GuardrailHit, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class ParsedSession:
    """One parsed session transcript, shaped for the writers: the `sessions` row, its snapshot tables' rows and its
    compaction-summary topics."""

    session_id: str
    project: str
    project_name: str
    title: str | None
    title_display: str | None
    tags: str | None
    client: str | None
    machine: str
    file_path: str
    source_env: str | None
    file_size: int
    exchange_count: int
    message_count: int
    start_time: str | None
    end_time: str | None
    duration_minutes: int | None
    active_minutes: int
    active_days: int
    project_id: str | None
    project_display: str | None
    cwd: str | None
    git_branch: str | None
    cc_version: str | None
    entrypoint: str | None
    is_automated: bool
    interrupts: int
    tool_errors: int
    ask_user_questions: int
    corrections: int
    model: str | None
    has_compaction: bool
    compaction_count: int
    parser_version: int
    file_hash: str
    snapshots: Snapshots
    topics: tuple[SummaryTopic, ...]
    agent_calls: tuple[AgentCall, ...]  # the transcript's Agent and Skill calls, for linking its children (A2)
