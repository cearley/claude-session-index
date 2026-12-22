"""Indexing a session's subagent transcripts as its children (A2 D2, D4, D5).

The file side of the subagent pass: which `agent-<id>.jsonl` files a session has (on disk, or archived once
they're gone), the due check, reading each child and its metadata, and writing the rows. The link facts come from
`subagent_shape` (pure). A session and its children are one unit: the indexer calls `parse_children` before its
upsert and `write_children` inside it, so one commit (or one rollback) covers them all.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import sqlite3
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

try:
    from . import index_writers, parsing, subagent_shape, transcript_scan, transcripts
    from .records import AgentCall, AgentEnd, AgentMeta, ArchiveFile, ChildBatch, ParsedChild, StoredChild, rows_as
    from .sql import ArchiveSQL, SubagentSQL
except ImportError:  # script mode: session_index/ itself on sys.path
    import index_writers
    import parsing
    import subagent_shape
    import transcript_scan
    import transcripts
    from records import AgentCall, AgentEnd, AgentMeta, ArchiveFile, ChildBatch, ParsedChild, StoredChild, rows_as
    from sql import ArchiveSQL, SubagentSQL

# Agents Claude Code starts itself, not a session's work (DOMAIN.md, Subagent transcripts). A new harness prefix
# gets indexed, shows in `sessions agents`, and is added here.
HARNESS_PREFIXES = ("aprompt_suggestion-", "acompact-", "aside_question-")
_PREFIX, _SUFFIX = "agent-", ".jsonl"


@dataclass(frozen=True, slots=True)
class _Read:
    """One child file as read: its stat (None when even that failed) and entries (None when unreadable)."""

    source_path: str
    agent_id: str
    stat: os.stat_result | None
    entries: list[dict[str, object]] | None
    meta: AgentMeta | None


def agent_id_of(path: Path) -> str | None:
    """The agent id of a child transcript's path, or None for any other file and for harness agents."""
    name = path.name
    if not (name.startswith(_PREFIX) and name.endswith(_SUFFIX)) or path.parent.name != "subagents":
        return None
    agent_id = name[len(_PREFIX) : -len(_SUFFIX)]
    return agent_id if agent_id and not agent_id.startswith(HARNESS_PREFIXES) else None


def subagents_dir(transcript: Path) -> Path:
    """`<project-dir>/<session_id>/subagents/`, beside the session's transcript."""
    return transcript.parent / transcript.stem / "subagents"


def child_files(transcript: Path) -> list[Path]:
    """The session's child transcripts on disk, sorted; the folder isn't recursed into."""
    try:
        found = sorted(subagents_dir(transcript).glob(f"{_PREFIX}*{_SUFFIX}"))
    except OSError:
        return []
    return [p for p in found if agent_id_of(p) is not None and p.is_file()]


def _stored(conn: sqlite3.Connection, session_id: str) -> dict[str, StoredChild]:
    return {r.agent_id: r for r in rows_as(StoredChild, conn.execute(SubagentSQL.stored_children, (session_id,)))}


def children_due(conn: sqlite3.Connection, transcript: Path, session_id: str) -> bool:
    """True when a child file on disk has no row, another size or mtime than its row, or an older parser version.
    Only stats are read. A gone child isn't due: its row stays as it is (D4)."""
    stored = _stored(conn, session_id)
    for path in child_files(transcript):
        row = stored.get(agent_id_of(path) or "")
        if row is not None and row.file_path != str(path) and Path(row.file_path).exists():
            continue  # the row is another environment's copy of the same session (as `_needs_reparse` skips one)
        try:
            stat = path.stat()
        except OSError:
            return True
        if row is None or (row.file_size, row.mtime_ns) != (stat.st_size, stat.st_mtime_ns):
            return True
        if (row.parser_version or 0) < parsing.PARSER_VERSION:
            return True
    return False


def _archived_children(
    conn: sqlite3.Connection, transcript: Path, session_id: str, source_env: str | None
) -> list[str]:
    """The source paths of the session's archived child transcripts (A1 archives the sidecar folder)."""
    if source_env is None:
        return []
    folder = subagents_dir(transcript)
    rows = rows_as(ArchiveFile, conn.execute(ArchiveSQL.session_files, (source_env, session_id)))
    return [
        r.source_path
        for r in rows
        if not r.is_transcript and Path(r.source_path).parent == folder and agent_id_of(Path(r.source_path))
    ]


def _read_meta(db_path: Path, archive_dir: Path, path: str) -> AgentMeta | None:
    """The child's metadata, from the source or its archive copy; absent when missing or not a JSON object."""
    with transcripts.readable(db_path, path, archive_dir, quiet=True, child=True) as readable:
        if readable is None:
            return None
        try:
            return subagent_shape.meta_from(json.loads(readable.read_text(encoding="utf-8")))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return None


def _read(db_path: Path, archive_dir: Path, source_path: str) -> _Read:
    agent_id = agent_id_of(Path(source_path)) or ""
    meta_path = source_path[: -len(_SUFFIX)] + ".meta.json"
    with transcripts.readable(db_path, source_path, archive_dir, quiet=True, child=True) as path:
        stat = entries = None
        if path is None:
            print(f"Subagent transcript unreadable: {source_path}", file=sys.stderr)
        else:
            try:
                stat = path.stat()
            except OSError:
                stat = None
            entries = transcript_scan.read_entries(path, f"subagent {agent_id}")
    return _Read(source_path, agent_id, stat, entries, _read_meta(db_path, archive_dir, meta_path))


def _shallow_hash(stat: os.stat_result) -> str:
    """As the indexer hashes a session: size and mtime, not contents."""
    return hashlib.md5(f"{stat.st_size}:{stat.st_mtime}".encode(), usedforsecurity=False).hexdigest()


def _child(session_id: str, read: _Read, calls: Sequence[AgentCall], correction_patterns: Sequence[str]) -> ParsedChild:
    call = subagent_shape.find_call(calls, read.agent_id, read.meta)
    agent_type, description = subagent_shape.described(read.meta, call)
    stat = read.stat
    unreadable = ParsedChild(
        agent_key=f"{session_id}/{read.agent_id}",
        session_id=session_id,
        agent_id=read.agent_id,
        parent_agent_id=read.meta.parent_agent_id if read.meta else None,
        agent_type=agent_type,
        team_name=read.meta.team_name if read.meta else None,
        description=description,
        prompt=None,
        start_time=None,
        end_time=None,
        active_minutes=0,
        interrupts=0,
        tool_errors=0,
        ask_user_questions=0,
        ended=AgentEnd.UNREADABLE,
        model=None,
        cc_version=None,
        file_path=read.source_path,
        file_size=stat.st_size if stat else 0,
        mtime_ns=stat.st_mtime_ns if stat else 0,
        file_hash=None,
        parser_version=parsing.PARSER_VERSION,
        snapshots=None,
    )
    if read.entries is None or stat is None:
        return unreadable
    facts, snapshots = transcript_scan.scan(read.entries, correction_patterns, f"subagent {read.agent_id}")
    return dataclasses.replace(
        unreadable,
        prompt=subagent_shape.child_prompt(read.entries),
        start_time=facts.start_time,
        end_time=facts.end_time,
        active_minutes=facts.active_minutes,
        interrupts=facts.interrupts,
        tool_errors=facts.tool_errors,
        ask_user_questions=facts.ask_user_questions,
        ended=subagent_shape.how_it_ended(read.meta, call),
        model=facts.model,
        cc_version=facts.cc_version,
        file_hash=_shallow_hash(stat),
        snapshots=snapshots,
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class ChildSource:
    """Where one indexer finds children: its DB (for archive rows), archive folder and correction patterns."""

    db_path: Path
    archive_dir: Path
    correction_patterns: tuple[str, ...]


def parse_children(
    conn: sqlite3.Connection,
    source: ChildSource,
    transcript: Path,
    source_env: str | None,
    parent_calls: Sequence[AgentCall],
) -> ChildBatch:
    """Read and parse every child of the session whose **recorded** transcript path is `transcript` (never the
    temp copy a rebuild reads; its stem is the session id): the files on disk, plus archived ones whose source is
    gone (D5). A parse bug propagates, as one in a session does. An unreadable child counts as an error and keeps
    its old row; with no old row it gets an `unreadable` row with no facts."""
    session_id = transcript.stem
    paths = sorted(
        {str(p) for p in child_files(transcript)} | set(_archived_children(conn, transcript, session_id, source_env))
    )
    reads = [_read(source.db_path, source.archive_dir, p) for p in paths]
    # A nested child's starting call is in its parent agent's transcript, so every child's calls count too.
    calls = [*parent_calls, *(c for r in reads if r.entries is not None for c in subagent_shape.agent_calls(r.entries))]
    stored = _stored(conn, session_id)
    unreadable = {r.agent_id for r in reads if r.entries is None or r.stat is None}
    children = tuple(
        _child(session_id, r, calls, source.correction_patterns)
        for r in reads
        if not (r.agent_id in unreadable and r.agent_id in stored)
    )
    return ChildBatch(children=children, errors=len(unreadable))


def write_children(conn: sqlite3.Connection, children: Sequence[ParsedChild]) -> None:
    """Each child's row and, unless it was unreadable, its per-session-table rows under its key. Runs inside the
    session's upsert transaction; the caller commits."""
    now = datetime.now().isoformat()
    for c in children:
        conn.execute(
            SubagentSQL.upsert_child,
            (
                c.agent_key,
                c.session_id,
                c.agent_id,
                c.parent_agent_id,
                c.agent_type,
                c.team_name,
                c.description,
                c.prompt,
                c.start_time,
                c.end_time,
                c.active_minutes,
                c.interrupts,
                c.tool_errors,
                c.ask_user_questions,
                c.ended.value,
                c.model,
                c.cc_version,
                c.file_path,
                c.file_size,
                c.mtime_ns,
                c.file_hash,
                c.parser_version,
                now,
            ),
        )
        if c.snapshots is not None:
            index_writers.write_snapshots(conn, c.agent_key, c.snapshots)
