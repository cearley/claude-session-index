"""Records for parsing.py: one transcript's facts, as `scan_transcript` returns them (D8)."""

from __future__ import annotations

from dataclasses import dataclass

from .base import TextEnum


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


@dataclass(frozen=True, slots=True, kw_only=True)
class Event:
    """One ordered event (a `session_events` row). `seq` is its position in the transcript's event
    stream: timestamps tie, `seq` never does."""

    seq: int
    ts: str | None
    kind: EventKind
    name: str | None  # tool/agent/skill/slash name, compaction trigger, or the failing tool; None if none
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
