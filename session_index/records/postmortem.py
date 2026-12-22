"""Records for `sessions postmortem` (A4 D7): one session's rows from each table, and the page built from them."""

from __future__ import annotations

from dataclasses import dataclass

from .footprint import PieceGroup
from .subagent import ChildRow


@dataclass(frozen=True, slots=True, kw_only=True)
class PostmortemSession:
    """`PostmortemSQL.session`: the header and the session's own friction counts."""

    session_id: str
    title_display: str | None
    project_name: str | None
    source_env: str | None
    start_time: str | None
    active_minutes: int | None
    cc_version: str | None
    parser_version: int | None
    interrupts: int | None
    tool_errors: int | None
    ask_user_questions: int | None
    corrections: int | None


@dataclass(frozen=True, slots=True, kw_only=True)
class EventRow:
    """`PostmortemSQL.events`: one event of the session or a subagent (`owner`, its key)."""

    owner: str
    ts: str | None
    kind: str  # an EventKind value, or `answer`: a user's answer to a question, stored as a failed result
    name: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class HookCount:
    """`PostmortemSQL.hook_counts`: how many runs of a hook name had an outcome (a HookOutcome value)."""

    hook_name: str
    outcome: str
    count: int


@dataclass(frozen=True, slots=True, kw_only=True)
class HookProblem:
    """`PostmortemSQL.hook_problems`: one run that blocked, errored or was cancelled."""

    ts: str | None
    hook_name: str
    outcome: str
    command: str | None
    message: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class RepeatedProblem:
    """A `HookProblem`, the first of `count` with the same hook, outcome, command and first message line."""

    first: HookProblem
    count: int


@dataclass(frozen=True, slots=True, kw_only=True)
class HitRow:
    """`PostmortemSQL.hits`: one guardrail hit of the session or a subagent (`owner`, its key)."""

    owner: str
    ts: str | None
    kind: str  # a GuardrailKind value
    hook_name: str | None
    command: str | None
    tool: str | None
    source: str | None  # a DenialSource value
    followed_by: str | None  # a FollowedBy value
    message: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class ChildCounts:
    """`PostmortemSQL.child_counts`: one subagent's own counts."""

    agent_id: str
    hook_runs: int
    hits: int
    other_failures: int
    interrupts: int
    tool_errors: int


@dataclass(frozen=True, slots=True, kw_only=True)
class SkillLoad:
    """A skill or slash command, in order of first use. `size` is its bytes in the session's own context, None when
    the footprint has none under its name, or an earlier line has them (a skill used both by Claude and as a slash
    command)."""

    name: str
    uses: int
    first_ts: str | None
    size: int | None


@dataclass(frozen=True, slots=True, kw_only=True)
class McpUse:
    """One MCP server's calls, how many failed (blocked and denied ones included), and its tools by calls."""

    server: str
    calls: int
    failed: int
    tools: tuple[tuple[str, int], ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class FootprintHighlights:
    """The session's own context: its size at the last turn and its peak, and the largest piece groups."""

    turns: int
    last: int
    peak: int
    peak_turn: int
    top: tuple[PieceGroup, ...]
    has_shapes: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class Compaction:
    """One compaction, with the context size of the turns around it when both are known."""

    ts: str | None
    trigger: str | None
    before: int | None
    after: int | None


@dataclass(frozen=True, slots=True, kw_only=True)
class ChildLine:
    """One subagent in the tree, with its own counts."""

    depth: int
    child: ChildRow
    counts: ChildCounts


@dataclass(frozen=True, slots=True, kw_only=True)
class Postmortem:
    """Everything `sessions postmortem` prints for one session."""

    session: PostmortemSession
    has_events: bool  # False when it was last indexed before the event log, so nothing below built from it is known
    skills: tuple[SkillLoad, ...]
    unnamed_skills: PieceGroup | None  # skill bodies the transcript doesn't name
    mcp: tuple[McpUse, ...]
    hooks: tuple[HookCount, ...]
    hook_bytes: tuple[PieceGroup, ...]  # `hook` pieces by hook event
    problems: tuple[RepeatedProblem, ...]
    hits: tuple[HitRow, ...]
    other_failures: tuple[tuple[str, int], ...]  # failed results that are no hit or answer, by tool
    answers: int  # users' answers to questions, stored as failed results
    footprint: FootprintHighlights | None
    compactions: tuple[Compaction, ...]
    children: tuple[ChildLine, ...]
