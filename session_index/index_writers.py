"""The snapshot-table writers for one parsed session (moved out of `indexer.py` in A5 group 0).

Each table here has the snapshot lifecycle (DOMAIN.md invariant 3): a session's rows are deleted and
re-inserted on every parse, since every row is rederivable from the transcript. They run inside the
caller's transaction; `SessionIndexer._upsert_session` commits or rolls back. `write_snapshots` then records
the session's format observations, which accumulate instead (A5 D3, D8).
"""

from __future__ import annotations

import sqlite3

try:
    from . import format_canary
    from .records import ParsedSession
    from .sql import IndexerSQL
except ImportError:
    import format_canary
    from records import ParsedSession
    from sql import IndexerSQL


def write_snapshots(conn: sqlite3.Connection, data: ParsedSession) -> None:
    """Replace every snapshot table's rows for `data.session_id`, then record its format observations."""
    _write_counts(conn, data)
    _write_models(conn, data)
    _write_content(conn, data)
    _write_files(conn, data)
    _write_activity(conn, data)
    _write_events(conn, data)
    format_canary.record(conn, data.session_id, data.sightings)


def _write_counts(conn: sqlite3.Connection, data: ParsedSession) -> None:
    """Tools, agents and skills (F2): one row per name, with its count."""
    sid = data.session_id
    conn.execute(IndexerSQL.delete_tools, (sid,))
    conn.executemany(IndexerSQL.insert_tool, [(sid, tool, n) for tool, n in data.tools.items()])
    conn.execute(IndexerSQL.delete_agents, (sid,))
    conn.executemany(IndexerSQL.insert_agent, [(sid, agent, n) for agent, n in data.agents.items()])
    conn.execute(IndexerSQL.delete_skills, (sid,))
    conn.executemany(IndexerSQL.insert_skill, [(sid, name, src, n) for (name, src), n in data.skills.items()])


def _write_models(conn: sqlite3.Connection, data: ParsedSession) -> None:
    """Per-model message and token usage (F6)."""
    conn.execute(IndexerSQL.delete_models, (data.session_id,))
    rows = [
        (
            data.session_id,
            m.model,
            m.messages,
            m.input_tokens,
            m.output_tokens,
            m.cache_creation_input_tokens,
            m.cache_read_input_tokens,
        )
        for m in data.models
    ]
    conn.executemany(IndexerSQL.insert_model, rows)


def _write_content(conn: sqlite3.Connection, data: ParsedSession) -> None:
    """The FTS search rows, one per role present (N1, fixes G1)."""
    conn.execute(IndexerSQL.delete_content, (data.session_id,))
    for role, content in (
        ("user", data.fts_content),
        ("assistant", data.fts_assistant_content),
        ("summary", data.fts_summary_content),
    ):
        if content:
            conn.execute(IndexerSQL.insert_content, (data.session_id, role, content))


def _write_files(conn: sqlite3.Connection, data: ParsedSession) -> None:
    """The files-touched rows (N2, fixes G2)."""
    conn.execute(IndexerSQL.delete_files, (data.session_id,))
    rows = [(data.session_id, f.path, f.rel_path, f.op, f.count, f.first_ts, f.last_ts) for f in data.files]
    conn.executemany(IndexerSQL.insert_file, rows)


def _write_activity(conn: sqlite3.Connection, data: ParsedSession) -> None:
    """Active minutes per local day (N5, serves UC3)."""
    conn.execute(IndexerSQL.delete_activity, (data.session_id,))
    rows = [(data.session_id, day, minutes) for day, minutes in data.activity_by_day.items()]
    conn.executemany(IndexerSQL.insert_activity, rows)


def _write_events(conn: sqlite3.Connection, data: ParsedSession) -> None:
    """The ordered event log (N7)."""
    conn.execute(IndexerSQL.delete_events, (data.session_id,))
    rows = [(data.session_id, e.seq, e.ts, e.kind.value, e.name, e.detail) for e in data.events]
    conn.executemany(IndexerSQL.insert_event, rows)
