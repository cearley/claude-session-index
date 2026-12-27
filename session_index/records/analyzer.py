"""Records for analyzer.py: `sessions context` and `sessions analytics` (D3, D7)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Generic, Literal

from .base import R
from .search import ToolTotal

# --- get_context(), extract_exchanges() and last_messages() ---


@dataclass(frozen=True, slots=True, kw_only=True)
class ContextSession:
    """`context_session`: the session `sessions context` shows."""

    session_id: str
    file_path: str
    title_display: str | None
    project_name: str | None
    client: str | None
    start_time: str | None
    exchange_count: int | None
    duration_minutes: int | None


@dataclass(frozen=True, slots=True, kw_only=True)
class Exchange:
    """A user message and the assistant replies up to the next one, from the raw transcript. Each text
    is cut to the caller's max_chars, with `...` appended when cut."""

    user: str
    assistant: str
    timestamp: str | None  # the user message's: "" when it has none, None for a JSONL `"timestamp": null`


@dataclass(frozen=True, slots=True, kw_only=True)
class Context:
    """get_context(): a session and its exchanges, those matching `query` when one is given."""

    kind: Literal["context"] = "context"
    session: ContextSession
    query: str | None
    exchanges: tuple[Exchange, ...]
    total_matches: int


@dataclass(frozen=True, slots=True, kw_only=True)
class ContextError:
    """get_context() for a session ID (or prefix) that matches no session."""

    kind: Literal["error"] = "error"
    error: str


@dataclass(frozen=True, slots=True, kw_only=True)
class LastMessages:
    """last_messages(): a session's most recent cleaned user prompts, oldest first, and Claude's last
    non-empty reply (None if there is none)."""

    user_prompts: tuple[str, ...]
    last_assistant: str | None


# --- analytics(): column-only rows (the annotations are what SQLite returns) ---


@dataclass(frozen=True, slots=True, kw_only=True)
class ClientTime:
    """`time_per_client`: sessions and time per client."""

    client: str
    sessions: int
    active_minutes: int
    total_minutes: int | None
    avg_exchanges: float | None


@dataclass(frozen=True, slots=True, kw_only=True)
class Overview:
    """`overview`: totals and averages over the period. All but the count are None when no session
    matches."""

    total_sessions: int
    total_active_minutes: int | None
    avg_active_minutes: float | None
    total_minutes: int | None
    avg_duration: float | None
    avg_exchanges: float | None
    compacted_sessions: int | None


@dataclass(frozen=True, slots=True, kw_only=True)
class TopicCount:
    """`top_topics`: how often a topic was captured."""

    topic: str
    mentions: int
    source: str


@dataclass(frozen=True, slots=True, kw_only=True)
class ProjectTime:
    """`by_project`: sessions and time per project identity, labelled with its name."""

    project_name: str | None
    sessions: int
    active_minutes: int
    total_minutes: int | None


@dataclass(frozen=True, slots=True, kw_only=True)
class DayTrend:
    """`daily_trend`: sessions and time per start date (None for sessions without a start time)."""

    day: str | None
    sessions: int
    active_minutes: int
    minutes: int | None


@dataclass(frozen=True, slots=True, kw_only=True)
class ToolTrend:
    """`tool_trends`: a tool's uses this week and last week, by last activity."""

    tool_name: str
    this_week: int | None
    last_week: int | None


@dataclass(frozen=True, slots=True, kw_only=True)
class EnvTime:
    """`by_env`: sessions and time per environment (source_env)."""

    env: str | None
    sessions: int
    active_minutes: int
    total_minutes: int | None

    @property
    def bucket(self) -> str | None:
        """The cost bucket (`cost_per_model`'s, grouped by env) this row is priced as."""
        return self.env


@dataclass(frozen=True, slots=True, kw_only=True)
class ModelTokens:
    """`by_model`: sessions, messages and tokens per model."""

    model: str
    sessions: int
    messages: int | None
    total_tokens: int | None

    @property
    def bucket(self) -> str | None:
        """The cost bucket (`cost_per_model`'s, grouped by model) this row is priced as."""
        return self.model


@dataclass(frozen=True, slots=True, kw_only=True)
class SkillUse:
    """`by_skill`: a skill's uses and the sessions using it."""

    skill_name: str
    uses: int | None
    sessions: int


@dataclass(frozen=True, slots=True, kw_only=True)
class McpServerUse:
    """`by_mcp_server`: an MCP server's calls, distinct tools and sessions."""

    server: str
    calls: int | None
    tools: int
    sessions: int


# --- analytics(): results (D3, D7) ---


@dataclass(frozen=True, slots=True, kw_only=True)
class Priced(Generic[R]):
    """An env or model breakdown row with N4's estimated cost. With a price table: its estimated USD
    (None if none of its models is priced) and its sorted unpriced models. Without one both are None.

    Construct it unsubscripted (`Priced(row=...)`): on Python 3.10 `Priced[X](...)` fails, because
    setting `__orig_class__` on a frozen slots dataclass raises."""

    row: R
    estimated_cost: float | None
    unpriced_models: tuple[str, ...] | None


@dataclass(frozen=True, slots=True, kw_only=True)
class Analytics:
    """`sessions analytics`: every section under the same filters. All but the two trends cover the
    period; the trends cover the last 14 days."""

    period: str  # "this week", "this month" or "all time"
    overview: Overview
    time_per_client: tuple[ClientTime, ...]
    by_project: tuple[ProjectTime, ...]
    daily_trend: tuple[DayTrend, ...]
    tool_trends: tuple[ToolTrend, ...]
    top_tools: tuple[ToolTotal, ...]
    top_topics: tuple[TopicCount, ...]
    by_env: tuple[Priced[EnvTime], ...]
    by_model: tuple[Priced[ModelTokens], ...]
    by_skill: tuple[SkillUse, ...]
    by_mcp_server: tuple[McpServerUse, ...]
    estimated_cost: float | None  # the models' total USD with a price table; None without one
    unpriced_models: tuple[str, ...] | None  # sorted, across all models; None without a price table
