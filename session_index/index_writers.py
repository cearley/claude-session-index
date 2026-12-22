"""The snapshot-table writers for one parsed transcript (moved out of `indexer.py` in A5 group 0), written under
one owner key: a session id, or a subagent's child key (A2 D1).

Each table here has the snapshot lifecycle (DOMAIN.md invariant 3): an owner's rows are deleted and
re-inserted on every parse, since every row is rederivable from the transcript. They run inside the
caller's transaction; `SessionIndexer._upsert_session` commits or rolls back. `write_snapshots` then records
the transcript's format observations, which accumulate instead (A5 D3, D8).
"""

from __future__ import annotations

import sqlite3

try:
    from . import format_canary
    from .records import Snapshots
    from .sql import IndexerSQL
except ImportError:
    import format_canary
    from records import Snapshots
    from sql import IndexerSQL


def write_snapshots(conn: sqlite3.Connection, owner: str, data: Snapshots) -> None:
    """Replace every snapshot table's rows for `owner`, then record its format observations under it."""
    _write_counts(conn, owner, data)
    _write_models(conn, owner, data)
    _write_content(conn, owner, data)
    _write_files(conn, owner, data)
    _write_activity(conn, owner, data)
    _write_events(conn, owner, data)
    _write_footprint(conn, owner, data)
    _write_hooks(conn, owner, data)
    format_canary.record(conn, owner, data.sightings)


def _write_counts(conn: sqlite3.Connection, sid: str, data: Snapshots) -> None:
    """Tools, agents and skills (F2): one row per name, with its count."""
    conn.execute(IndexerSQL.delete_tools, (sid,))
    conn.executemany(IndexerSQL.insert_tool, [(sid, tool, n) for tool, n in data.tools.items()])
    conn.execute(IndexerSQL.delete_agents, (sid,))
    conn.executemany(IndexerSQL.insert_agent, [(sid, agent, n) for agent, n in data.agents.items()])
    conn.execute(IndexerSQL.delete_skills, (sid,))
    conn.executemany(IndexerSQL.insert_skill, [(sid, name, src, n) for (name, src), n in data.skills.items()])


def _write_models(conn: sqlite3.Connection, sid: str, data: Snapshots) -> None:
    """Per-model message and token usage (F6)."""
    conn.execute(IndexerSQL.delete_models, (sid,))
    rows = [
        (
            sid,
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


def _write_content(conn: sqlite3.Connection, sid: str, data: Snapshots) -> None:
    """The FTS search rows, one per role present (N1, fixes G1)."""
    conn.execute(IndexerSQL.delete_content, (sid,))
    for role, content in (
        ("user", data.fts_content),
        ("assistant", data.fts_assistant_content),
        ("summary", data.fts_summary_content),
    ):
        if content:
            conn.execute(IndexerSQL.insert_content, (sid, role, content))


def _write_files(conn: sqlite3.Connection, sid: str, data: Snapshots) -> None:
    """The files-touched rows (N2, fixes G2)."""
    conn.execute(IndexerSQL.delete_files, (sid,))
    rows = [(sid, f.path, f.rel_path, f.op, f.count, f.first_ts, f.last_ts) for f in data.files]
    conn.executemany(IndexerSQL.insert_file, rows)


def _write_activity(conn: sqlite3.Connection, sid: str, data: Snapshots) -> None:
    """Active minutes per local day (N5, serves UC3)."""
    conn.execute(IndexerSQL.delete_activity, (sid,))
    rows = [(sid, day, minutes) for day, minutes in data.activity_by_day.items()]
    conn.executemany(IndexerSQL.insert_activity, rows)


def _write_events(conn: sqlite3.Connection, sid: str, data: Snapshots) -> None:
    """The ordered event log (N7)."""
    conn.execute(IndexerSQL.delete_events, (sid,))
    rows = [(sid, e.seq, e.ts, e.kind.value, e.name, e.detail) for e in data.events]
    conn.executemany(IndexerSQL.insert_event, rows)


def _write_footprint(conn: sqlite3.Connection, sid: str, data: Snapshots) -> None:
    """The context footprint (A3 D1): one row per turn, and one per piece in transcript order (`seq` from 0)."""
    conn.execute(IndexerSQL.delete_turns, (sid,))
    turns = [
        (sid, t.turn, t.ts, t.model, t.input_tokens, t.cache_read_tokens, t.cache_creation_tokens, t.output_tokens)
        for t in data.footprint.turns
    ]
    conn.executemany(IndexerSQL.insert_turn, turns)
    conn.execute(IndexerSQL.delete_footprint, (sid,))
    pieces = [(sid, seq, p.turn, p.kind.value, p.name, p.size) for seq, p in enumerate(data.footprint.pieces)]
    conn.executemany(IndexerSQL.insert_piece, pieces)


def _write_hooks(conn: sqlite3.Connection, sid: str, data: Snapshots) -> None:
    """Hook runs and guardrail hits (A4 D1), each in transcript order (`seq` from 0)."""
    conn.execute(IndexerSQL.delete_hooks, (sid,))
    runs = [
        (
            sid,
            seq,
            r.ts,
            r.hook_event,
            r.hook_name,
            r.tool_use_id,
            r.outcome.value,
            r.command,
            r.exit_code,
            r.duration_ms,
            r.message,
        )
        for seq, r in enumerate(data.hooks)
    ]
    conn.executemany(IndexerSQL.insert_hook, runs)
    conn.execute(IndexerSQL.delete_guardrails, (sid,))
    hits = [
        (
            sid,
            seq,
            h.event_seq,
            h.ts,
            h.kind.value,
            h.hook_name,
            h.command,
            h.tool,
            h.source.value if h.source else None,
            h.followed_by.value if h.followed_by else None,
            h.message,
        )
        for seq, h in enumerate(data.guardrails)
    ]
    conn.executemany(IndexerSQL.insert_guardrail, hits)
