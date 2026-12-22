"""The SQL layer: named queries from the `.sql` files in this package, and the
one place connections are set up.

A query file holds `-- name: <query_name>` headers, each followed by one
statement (aiosql's convention, so a later switch stays cheap). A `Queries`
subclass names its file and declares one `str` attribute per query. The
names are checked when the class is defined: a query missing from the file,
or one in the file that the class doesn't declare, raises immediately.
Call sites read `conn.execute(IndexerSQL.insert_event, params)`.

A dynamic query carries named `{slots}` (`{where}`, `{group_by}`, `{col}`, ...).
Only a `Template` fills them, from fragments whitelisted when it is made
(fixed parts, and the parts each `--by`-style choice selects); `{where}`
comes from `search_filters.Filters`. Values always stay `?` parameters. A whole-line
`--` comment may name a slot without being one; a trailing `-- …` comment
after SQL on the same line is still scanned, so don't write slots there.
"""

from __future__ import annotations

import inspect
import re
import sqlite3
from collections.abc import Iterable, Iterator, Mapping
from importlib import resources
from pathlib import Path
from typing import ClassVar, Protocol

BUSY_TIMEOUT_MS = 5000

_HEADER = re.compile(r"^--[ \t]*name:[ \t]*(\w+)[ \t]*$", re.MULTILINE)
_RESERVED = {"file", "queries", "registry"}


def _has_sql(text: str) -> bool:
    return any(ln.strip() and not ln.strip().startswith("--") for ln in text.splitlines())


def read_sql(name: str) -> str:
    """A file from this package (`schema.sql`, `migrations/0001_….sql`, a query
    file), found through the package itself so it also works in script mode."""
    return (resources.files(__name__) / name).read_text(encoding="utf-8")


def parse_queries(text: str, origin: str) -> dict[str, str]:
    """`-- name:` sections of a query file, in file order."""
    preamble, *sections = _HEADER.split(text)
    if _has_sql(preamble):
        raise ValueError(f"{origin}: SQL before the first '-- name:' header")
    queries: dict[str, str] = {}
    for name, body in zip(sections[::2], sections[1::2], strict=True):
        if name in queries:
            raise ValueError(f"{origin}: duplicate query name {name!r}")
        if name in _RESERVED or name.startswith("_"):
            raise ValueError(f"{origin}: query name {name!r} is reserved")
        if not _has_sql(body):
            raise ValueError(f"{origin}: empty query {name!r}")
        queries[name] = body.strip()
    return queries


class Queries:
    """Base class for one query file. Subclass with `file=` (a file in this
    package) or, in tests, `source=` (the text itself)."""

    registry: ClassVar[list[type[Queries]]] = []
    file: ClassVar[str]
    queries: ClassVar[dict[str, str]]

    def __init_subclass__(cls, *, file: str | None = None, source: str | None = None, **kwargs) -> None:
        super().__init_subclass__(**kwargs)
        from_file = source is None
        if source is None:
            if file is None:
                raise TypeError(f"{cls.__name__}: pass file= or source=")
            source = read_sql(file)
        origin = file or cls.__name__
        queries = parse_queries(source, origin)
        declared = set(inspect.get_annotations(cls))
        missing, extra = sorted(declared - queries.keys()), sorted(queries.keys() - declared)
        if missing or extra:
            problems = [
                f"{label} {', '.join(names)}" for label, names in (("missing", missing), ("undeclared", extra)) if names
            ]
            raise ValueError(f"{origin}: {'; '.join(problems)}")
        cls.file = origin
        cls.queries = queries
        for name, text in queries.items():
            setattr(cls, name, text)
        if from_file and all(c.__qualname__ != cls.__qualname__ for c in Queries.registry):
            Queries.registry.append(cls)


_SLOT = re.compile(r"\{(\w+)\}")


def _is_comment(line: str) -> bool:
    return line.lstrip().startswith("--")


def slot_names(text: str) -> list[str]:
    """A dynamic query's `{slot}` names, each once, in order of appearance.
    A `--` comment line can name a slot without being one."""
    return list(dict.fromkeys(n for ln in text.splitlines() if not _is_comment(ln) for n in _SLOT.findall(ln)))


def _check_parts(origin: str, slots: Iterable[str], parts: Iterable[str]) -> None:
    slots, parts = set(slots), set(parts)
    missing, extra = sorted(slots - parts), sorted(parts - slots)
    if missing or extra:
        problems = [f"{label} {', '.join(names)}" for label, names in (("missing", missing), ("extra", extra)) if names]
        raise ValueError(f"{origin}: {'; '.join(problems)}")


def fill(text: str, parts: Mapping[str, str]) -> str:
    """`text` with each `{slot}` replaced by its part. The parts must name
    exactly the query's slots."""
    _check_parts(text.split("\n", 1)[0][:60], slot_names(text), parts)
    return "\n".join(ln if _is_comment(ln) else _SLOT.sub(lambda m: parts[m.group(1)], ln) for ln in text.split("\n"))


class Where(Protocol):
    """What fills a `{where}` slot: search_filters.Filters, whose conditions are all
    whitelisted fragments and whose values are all `?` parameters."""

    @property
    def where(self) -> str: ...


class Template:
    """A dynamic query and the only fragments its slots may hold: `fixed`
    parts (always the same), one of `choices` (a `--by`-style key -> the
    parts that key selects), and `{where}` from a `Where` (search_filters.Filters).
    The slots are checked against the whitelist when the template is made.
    Every template registers itself, so one test can EXPLAIN each slot
    filled with each of its fragments."""

    registry: ClassVar[list[Template]] = []

    def __init__(
        self,
        query: str,
        *,
        fixed: Mapping[str, str] | None = None,
        choices: Mapping[str, Mapping[str, str]] | None = None,
    ) -> None:
        self.query = query
        self.fixed = dict(fixed or {})
        self.choices = {key: dict(parts) for key, parts in (choices or {"": {}}).items()}
        slots = set(slot_names(query)) - {"where"}
        origin = query.split("\n", 1)[0][:60]
        for parts in self.choices.values():
            _check_parts(origin, slots, [*self.fixed, *parts])
        Template.registry.append(self)

    def render(self, filters: Where | None = None, choice: str = "") -> str:
        """The query for `choice` (a key of `choices`; KeyError otherwise),
        with `{where}` from `filters`."""
        parts = {**self.fixed, **self.choices[choice]}
        if filters is not None:
            parts["where"] = filters.where
        return fill(self.query, parts)

    def variants(self) -> Iterator[dict[str, str]]:
        """Every whitelisted filling of the slots other than `{where}`."""
        for parts in self.choices.values():
            yield {**self.fixed, **parts}


def connect(db_path: Path | str, *, wal: bool = False, uri: bool = False) -> sqlite3.Connection:
    """A connection with `sqlite3.Row` rows and a 5 s busy timeout. `wal`
    (writers) also switches the DB to WAL with synchronous=NORMAL; `uri`
    reads db_path as a `file:` URI (the hook copier's `mode=rw`)."""
    conn = sqlite3.connect(str(db_path), timeout=BUSY_TIMEOUT_MS / 1000, uri=uri)
    conn.row_factory = sqlite3.Row
    if wal:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
    return conn


class MigrationSQL(Queries, file="migrations.sql"):
    """session_index/schema.py's Python migration steps' queries."""

    delete_orphan_projects: str
    short_project_id_rows: str
    set_session_project_id: str
    upsert_project_name: str
    refresh_project_first_seen: str


class IndexerSQL(Queries, file="indexer.sql"):
    """session_index/indexer.py's queries (config.py and topic_capture.py share a few)."""

    stored_project_id: str
    session_env_and_path: str
    project_exists: str
    update_project: str
    insert_project: str
    upsert_session: str
    delete_tools: str
    insert_tool: str
    delete_agents: str
    insert_agent: str
    delete_skills: str
    insert_skill: str
    delete_models: str
    insert_model: str
    find_topic: str
    insert_topic: str
    delete_content: str
    insert_content: str
    delete_files: str
    insert_file: str
    delete_activity: str
    insert_activity: str
    delete_events: str
    insert_event: str
    delete_turns: str
    insert_turn: str
    delete_footprint: str
    insert_piece: str
    delete_hooks: str
    insert_hook: str
    delete_guardrails: str
    insert_guardrail: str
    backfill_existing: str
    set_source_env: str
    incremental_existing: str
    has_sessions_table: str
    count_sessions: str
    count_topics: str
    count_tools: str
    count_agents: str
    sessions_by_project: str
    sessions_by_client: str
    top_tools: str
    sessions_with_topics: str
    date_range: str


class SearchSQL(Queries, file="search.sql"):
    """session_index/search.py's queries."""

    env_dirs: str
    session_ids_with_prefix: str
    search_result_session: str
    session_header: str
    topic_timeline: str
    sessions_using_tool: str
    top_tools: str
    sessions_using_skill: str
    top_skills: str
    files_in_session: str
    sessions_touching_path: str
    latest_compaction_summary: str
    topics_compact: str
    search_content: str
    search_snippets: str
    find_sessions: str
    activity: str
    cost: str
    cost_per_model: str
    friction: str
    first_tool_audit: str
    memory_report: str


class AnalyzerSQL(Queries, file="analyzer.sql"):
    """session_index/analyzer.py's queries."""

    context_session: str
    time_per_client: str
    overview: str
    top_tools: str
    top_topics: str
    by_project: str
    daily_trend: str
    tool_trends: str
    by_env: str
    by_model: str
    by_skill: str
    by_mcp_server: str


class FootprintSQL(Queries, file="footprint.sql"):
    """session_index/footprint.py's queries (A3)."""

    has_footprint_table: str
    turns_of: str
    pieces_of: str
    by_group: str


class HookSQL(Queries, file="hooks.sql"):
    """session_index/hooks_cli.py's queries (A4)."""

    has_hook_tables: str
    by_name: str
    by_session: str
    failing_commands: str
    blocking_commands: str


class PostmortemSQL(Queries, file="postmortem.sql"):
    """session_index/postmortem.py's queries (A4)."""

    session: str
    has_events: str
    events: str
    hook_counts: str
    hook_problems: str
    hits: str
    child_counts: str


class SkillInventorySQL(Queries, file="skill_inventory.sql"):
    """session_index/skill_inventory.py's queries (A4)."""

    used: str
    used_in: str


class SubagentSQL(Queries, file="subagent.sql"):
    """session_index/subagent_index.py's queries (A2)."""

    has_subagent_table: str
    stored_children: str
    upsert_child: str
    children_of: str
    child_file: str


class FormatSQL(Queries, file="format.sql"):
    """session_index/format_canary.py's queries (A5 D3)."""

    widen_observation: str
    insert_observation: str
    has_format_tables: str
    observations: str
    coverage: str
    ack_value: str


class ArchiveSQL(Queries, file="archive.sql"):
    """session_index/archive.py's, transcripts.py's and archive_admin.py's queries."""

    has_archive_table: str
    file_row: str
    has_copy_at: str
    upsert_file: str
    rebuild_candidates: str
    indexed_ids_with_prefix: str
    indexed_archived_transcripts: str
    unindexed_archived_transcripts: str
    status_files: str
    status_files_unarchived: str
    all_files: str
    prune_candidates: str
    indexed_path: str
    session_files: str
    delete_file: str
