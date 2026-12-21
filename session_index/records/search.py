"""Records for search.py's query results and indexer.get_stats (D3, D7)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from .base import ActivityDim
from .subagent import AgentRef

# --- search.py: column-only rows (one per query; the annotations are what SQLite returns) ---


@dataclass(frozen=True, slots=True, kw_only=True)
class SessionHeader:
    """`session_header`: the banner of `sessions topics`."""

    title_display: str | None
    start_time: str | None
    project_name: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class TopicEntry:
    """`topic_timeline`: one entry of a session's topic timeline."""

    topic: str
    captured_at: str
    exchange_number: int | None
    source: str


@dataclass(frozen=True, slots=True, kw_only=True)
class TopicBrief:
    """`topics_compact`: a topic shown on a search or find result."""

    topic: str
    source: str


@dataclass(frozen=True, slots=True, kw_only=True)
class ContentMatch:
    """`search_content`: a session's best-ranked full-text match, in its own content or a child's (A2 D8; the
    agent fields are set for a child's)."""

    content_rowid: int
    owner_id: str
    role: str
    agent_id: str | None
    agent_type: str | None
    agent_description: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class ContentSnippet:
    """`search_snippets`: the snippet of one kept match."""

    content_rowid: int
    snippet: str


@dataclass(frozen=True, slots=True, kw_only=True)
class SearchSession:
    """`search_result_session`: the session a search hit is in."""

    session_id: str
    project_name: str | None
    title: str | None
    title_display: str | None
    client: str | None
    tags: str | None
    exchange_count: int | None
    start_time: str | None
    duration_minutes: int | None
    has_compaction: int | None
    source_env: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class FindSession:
    """`find_sessions`: one session matching `find`'s filters."""

    session_id: str
    project_name: str | None
    title: str | None
    title_display: str | None
    client: str | None
    tags: str | None
    exchange_count: int | None
    start_time: str | None
    duration_minutes: int | None
    has_compaction: int | None
    source_env: str | None
    cwd: str | None
    git_branch: str | None
    cc_version: str | None
    entrypoint: str | None
    file_path: str
    active_minutes: int | None
    project_id: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class ToolSession:
    """`sessions_using_tool`: a session's use of a tool matching the name."""

    session_id: str
    title: str | None
    title_display: str | None
    start_time: str | None
    tool_name: str
    use_count: int | None


@dataclass(frozen=True, slots=True, kw_only=True)
class ToolTotal:
    """`top_tools`: one tool's uses across all sessions (and analytics' `top_tools`, under its filters)."""

    tool_name: str
    total: int | None
    session_count: int


@dataclass(frozen=True, slots=True, kw_only=True)
class SkillSession:
    """`sessions_using_skill`: a session's use of a skill matching the name."""

    session_id: str
    title: str | None
    title_display: str | None
    start_time: str | None
    skill_name: str
    source: str
    use_count: int | None


@dataclass(frozen=True, slots=True, kw_only=True)
class SkillTotal:
    """`top_skills`: one skill's (per source) uses across all sessions."""

    skill_name: str
    source: str
    total: int | None
    session_count: int


@dataclass(frozen=True, slots=True, kw_only=True)
class SessionFile:
    """`files_in_session`: one file (per op) a session touched."""

    session_id: str
    path: str
    rel_path: str | None
    op: str
    count: int | None
    first_ts: str | None
    last_ts: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class FileMatch:
    """`sessions_touching_path`: a session's touch (per op) of a matching path."""

    session_id: str
    title: str | None
    title_display: str | None
    start_time: str | None
    path: str
    rel_path: str | None
    op: str
    count: int | None
    last_ts: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class FirstToolMiss:
    """`first_tool_audit`: a session whose first tool calls lack the matched tool."""

    session_id: str
    title: str | None
    title_display: str | None
    start_time: str | None
    project_name: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class MemoryUse:
    """`memory_report`: one session's memory-tool calls among its tool calls.

    The two SUMs are NULL only if every tool event in the session lacks a name (session_events.name is
    nullable), which the parser doesn't produce for well-formed transcripts."""

    session_id: str
    title: str | None
    title_display: str | None
    start_time: str | None
    project_name: str | None
    tool_calls: int
    memory_calls: int
    memory_first_k: int


@dataclass(frozen=True, slots=True, kw_only=True)
class BucketModelUsage:
    """`cost_per_model`: one model's token sums within a cost (or analytics) bucket, for pricing.

    The SUMs are NULL only for usage rows written without token counts, which the parser doesn't produce."""

    bucket: str | None
    model: str
    input_tokens: int
    output_tokens: int
    cache_creation_input_tokens: int
    cache_read_input_tokens: int
    total_tokens: int


@dataclass(frozen=True, slots=True, kw_only=True)
class ActivityRow:
    """`activity`: active time per local day and/or project. Both dimension columns are always selected;
    the one not grouped by is None. The lists are comma-joined (GROUP_CONCAT)."""

    day: str | None
    project: str | None
    active_minutes: int | None
    session_count: int
    clients: str | None
    projects: str | None
    session_ids: str
    titles: str | None

    def dim(self, d: ActivityDim) -> str | None:
        """The value of one dimension column."""
        return self.day if d == ActivityDim.DAY else self.project

    def to_json(self, dims: Sequence[ActivityDim]) -> dict[str, object]:
        """The `--format json` object: the selected dimensions in the selected order, then the fixed
        columns in the query's order (D6)."""
        out: dict[str, object] = {d.value: self.dim(d) for d in dims}
        out.update(
            active_minutes=self.active_minutes,
            session_count=self.session_count,
            clients=self.clients,
            projects=self.projects,
            session_ids=self.session_ids,
            titles=self.titles,
        )
        return out


@dataclass(frozen=True, slots=True, kw_only=True)
class CostRow:
    """`cost`: one bucket's token usage. `label` is the bucket as shown (the project name, model, env or
    local start day); `group_key` is what it's grouped by, which differs from the label for projects.

    The token SUMs are NULL only for usage rows written without token counts, which the parser doesn't
    produce."""

    label: str | None
    group_key: str | None
    input_tokens: int
    output_tokens: int
    cache_creation_input_tokens: int
    cache_read_input_tokens: int
    total_tokens: int
    messages: int | None
    session_count: int


@dataclass(frozen=True, slots=True, kw_only=True)
class FrictionRow:
    """`friction`: per project or skill (`label`), how many of `session_count` sessions had each signal.

    Rows not parsed since N8 are left out by the query, so the four counts are set."""

    label: str | None
    session_count: int
    interrupted: int
    tool_errored: int
    asked_user: int
    corrected: int


# --- search.py: results with values Python adds after the query (D3) ---


@dataclass(frozen=True, slots=True, kw_only=True)
class SearchHit:
    """A full-text search result: the session, plus the best-ranked match's snippet and role."""

    session: SearchSession
    snippet: str
    matched_in: str  # the role whose text matched: user, assistant or summary
    topics: tuple[TopicBrief, ...]
    agent: AgentRef | None  # the child the best match is in (A2 D8); None for the session's own text


@dataclass(frozen=True, slots=True, kw_only=True)
class FoundSession:
    """A `find` (and `recent`) result: the session and its first topics."""

    session: FindSession
    topics: tuple[TopicBrief, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class CostLine:
    """A `cost` result: the bucket's row, its cache-hit rate (None when it read no input or cache), and with
    a price table its estimated USD (None if none of its models is priced) and its sorted unpriced models.
    Without a price table those two are None."""

    row: CostRow
    cache_hit_rate: float | None
    estimated_cost: float | None
    unpriced_models: tuple[str, ...] | None


# --- indexer.get_stats / SessionSearch.stats (D3, D7) ---


@dataclass(frozen=True, slots=True, kw_only=True)
class DateRange:
    """The first and last session start dates (YYYY-MM-DD); None when no session has a start time."""

    earliest: str | None
    latest: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class DbStats:
    """The `sessions stats` overview of the database."""

    kind: Literal["db_stats"] = "db_stats"
    total_sessions: int
    total_topics: int
    total_tools: int
    total_agents: int
    by_project: dict[str | None, int]  # sessions per project_name (NULL for sessions without one)
    by_client: dict[str, int]
    top_tools: dict[str, int]
    sessions_with_topics: int
    date_range: DateRange

    def to_json(self) -> dict[str, object]:
        """The `session-index --stats` JSON, keys in their historical order."""
        return {
            "total_sessions": self.total_sessions,
            "total_topics": self.total_topics,
            "total_tools": self.total_tools,
            "total_agents": self.total_agents,
            "by_project": self.by_project,
            "by_client": self.by_client,
            "top_tools": self.top_tools,
            "sessions_with_topics": self.sessions_with_topics,
            "date_range": {"earliest": self.date_range.earliest, "latest": self.date_range.latest},
        }


@dataclass(frozen=True, slots=True, kw_only=True)
class StatsUnavailable:
    """SessionSearch.stats() when no SessionIndexer can be imported (script-mode fallback only)."""

    kind: Literal["stats_unavailable"] = "stats_unavailable"
    error: str
