"""The SQL layer: named queries from the `.sql` files in this package, and the
one place connections are set up.

A query file holds `-- name: <query_name>` headers, each followed by one
statement (aiosql's convention, so a later switch stays cheap). A `Queries`
subclass names its file and declares one `str` attribute per query. The
names are checked when the class is defined: a query missing from the file,
or one in the file that the class doesn't declare, raises immediately.
Call sites read `conn.execute(IndexerSQL.insert_event, params)`.
"""

from __future__ import annotations

import inspect
import re
import sqlite3
from importlib import resources
from pathlib import Path
from typing import ClassVar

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


def connect(db_path: Path | str, *, wal: bool = False) -> sqlite3.Connection:
    """A connection with `sqlite3.Row` rows and a 5 s busy timeout. `wal`
    (writers) also switches the DB to WAL with synchronous=NORMAL."""
    conn = sqlite3.connect(str(db_path), timeout=BUSY_TIMEOUT_MS / 1000)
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


class AnalyzerSQL(Queries, file="analyzer.sql"):
    """session_index/analyzer.py's queries."""

    context_session: str
