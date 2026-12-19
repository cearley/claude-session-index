"""Typed records for query results, the checked row mapping, and closed string sets (docs/TYPES.md).

Standard library only, so the script-mode import fallbacks keep working."""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass, fields
from enum import Enum
from typing import TYPE_CHECKING, Literal, TypeVar

if TYPE_CHECKING:
    from _typeshed import DataclassInstance

R = TypeVar("R", bound="DataclassInstance")


def check_columns(cls: type[DataclassInstance], columns: Sequence[str]) -> list[str]:
    """The record's field names, once the columns are exactly those fields, each once.

    Raises ValueError naming any duplicate, missing and extra columns otherwise."""
    names = [f.name for f in fields(cls)]
    duplicates = sorted({c for c in columns if columns.count(c) > 1})
    missing = [n for n in names if n not in columns]
    extra = [c for c in columns if c not in names]
    problems = [
        f"{label} columns {cols}"
        for label, cols in (("duplicate", duplicates), ("missing", missing), ("extra", extra))
        if cols
    ]
    if problems:
        raise ValueError(f"{cls.__name__}: {'; '.join(problems)}")
    return names


def row_as(cls: type[R], row: sqlite3.Row) -> R:
    """Build a row record from a row whose columns are exactly the record's fields (check_columns).

    Values are passed through as SQLite returned them."""
    names = check_columns(cls, row.keys())
    return cls(**{n: row[n] for n in names})


def rows_as(cls: type[R], cursor: sqlite3.Cursor) -> list[R]:
    """Map every row of a cursor through the record, checking its columns once, even with no rows."""
    names = check_columns(cls, [d[0] for d in cursor.description])
    rows: list[sqlite3.Row] = cursor.fetchall()
    return [cls(**{n: row[n] for n in names}) for row in rows]


class TextEnum(str, Enum):
    """A closed string set whose members print as their value.

    For a plain `str, Enum` member, str() gives `Class.MEMBER` on every version, and format() gives the
    value on 3.10-3.11 but `Class.MEMBER` on 3.12+. These keep both the value everywhere."""

    def __str__(self) -> str:
        return str.__str__(self)

    def __format__(self, format_spec: str) -> str:
        return str.__format__(self, format_spec)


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
    """`search_content`: one full-text match, before the one-per-session cut."""

    session_id: str
    role: str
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
    """`top_tools`: one tool's uses across all sessions."""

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


# --- search.py: results with values Python adds after the query (D3) ---


@dataclass(frozen=True, slots=True, kw_only=True)
class SearchHit:
    """A full-text search result: the session, plus the best-ranked match's snippet and role."""

    session: SearchSession
    snippet: str
    matched_in: str  # the role whose text matched: user, assistant or summary
    topics: tuple[TopicBrief, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class FoundSession:
    """A `find` (and `recent`) result: the session and its first topics."""

    session: FindSession
    topics: tuple[TopicBrief, ...]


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
