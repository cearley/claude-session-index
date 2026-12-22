"""Records for hook activity (A4): one transcript's hook runs and guardrail hits, from `hook_shape`."""

from __future__ import annotations

from dataclasses import dataclass

from .base import TextEnum


class HookOutcome(TextEnum):
    """What one hook run did (`session_hooks.outcome`), stored as its value."""

    RAN = "ran"
    CONTEXT = "context"
    MESSAGE = "message"
    BLOCKED = "blocked"
    ERROR = "error"
    CANCELLED = "cancelled"
    STOPPED = "stopped"


class GuardrailKind(TextEnum):
    """What a guardrail hit is (`session_guardrails.kind`); also the event kind its result gets."""

    HOOK_BLOCK = "hook_block"
    DENIED = "denied"


class DenialSource(TextEnum):
    """Who or what denied a tool call (`session_guardrails.source`). `unapproved` is a command that needed an approval
    no one gave; `other` is a denial the transcript doesn't explain."""

    USER = "user"
    CLASSIFIER = "classifier"
    RULE = "rule"
    UNAPPROVED = "unapproved"
    SAFETY = "safety"
    MODE = "mode"
    OTHER = "other"


class FollowedBy(TextEnum):
    """What the user did right after a guardrail hit, before any further tool call."""

    INTERRUPT = "interrupt"
    CORRECTION = "correction"


@dataclass(frozen=True, slots=True, kw_only=True)
class HookRun:
    """One hook run (a `session_hooks` row). Its position among the transcript's runs is its `seq`."""

    ts: str | None
    hook_event: str
    hook_name: str  # the event, or `<event>:<tool, source or agent type>`
    tool_use_id: str | None
    outcome: HookOutcome
    command: str | None
    exit_code: int | None
    duration_ms: int | None
    message: str | None  # what explains the outcome; None for `ran` and `context`


@dataclass(frozen=True, slots=True, kw_only=True)
class GuardrailHit:
    """One hook block or permission denial (a `session_guardrails` row). Its position among the hits is its `seq`."""

    event_seq: int | None  # its result's `session_events.seq`; None for a Stop block, which has no event
    ts: str | None
    kind: GuardrailKind
    hook_name: str | None  # hook blocks only
    command: str | None  # hook blocks only: the hook's command, when the transcript names it
    tool: str | None  # None for a Stop block
    source: DenialSource | None  # denials only
    followed_by: FollowedBy | None
    message: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class Guardrails:
    """A transcript's hits, each one's index among its failed tool results (None for a Stop block), and how many
    failed results it has. The hits have no `event_seq` yet."""

    hits: tuple[GuardrailHit, ...]
    failures: tuple[int | None, ...]
    failed_results: int


@dataclass(frozen=True, slots=True, kw_only=True)
class HookTotal:
    """`HookSQL.by_name`: one hook name across sessions. `runs` are the outcomes ran, error and cancelled; `blocks` are
    guardrail hits, and `followed` those an interrupt or correction came after."""

    hook_name: str
    runs: int
    contexts: int
    messages: int
    blocks: int
    errors: int
    cancelled: int
    stopped: int
    followed: int
    session_count: int


@dataclass(frozen=True, slots=True, kw_only=True)
class HookSession:
    """`HookSQL.by_session`: one session's activity under the hook names asked for."""

    session_id: str
    title_display: str | None
    start_time: str | None
    runs: int
    blocks: int
    errors: int


@dataclass(frozen=True, slots=True, kw_only=True)
class FailingCommand:
    """`HookSQL.failing_commands`: a hook command that errored or was cancelled, with its last failure's message."""

    command: str | None
    outcome: str  # a HookOutcome value: error or cancelled
    count: int
    message: str | None
    last_ts: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class BlockingCommand:
    """`HookSQL.blocking_commands`: how many blocks a command made; None is every block that names no command."""

    command: str | None
    count: int
