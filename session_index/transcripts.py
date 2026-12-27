"""A session's transcript as a plain file, whether or not its source is still on disk (A1 D5, D6).

`readable` gives the source when it exists, else a temp decompression of its archive copy, so the readers
(`get_context`, the resume card and the indexer's rebuild) keep taking a path. `archived_session` finds the copy
`sessions index --session` rebuilds from when no source file matches. Neither migrates the DB.
"""

from __future__ import annotations

import dataclasses
import os
import shutil
import sqlite3
import sys
import tempfile
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from pathlib import Path

try:
    from . import config
    from .archive_store import CopyError, open_copy
    from .records import ArchivedTranscript, ArchiveFile, ContextSession, row_as, rows_as
    from .search import FULL_SESSION_ID_LEN, AmbiguousSessionId, resolve_session_id
    from .sql import AnalyzerSQL, ArchiveSQL, SubagentSQL
    from .sql import connect as sql_connect
except ImportError:  # script mode: session_index/ itself on sys.path
    import config
    from archive_store import CopyError, open_copy
    from records import ArchivedTranscript, ArchiveFile, ContextSession, row_as, rows_as
    from search import FULL_SESSION_ID_LEN, AmbiguousSessionId, resolve_session_id
    from sql import AnalyzerSQL, ArchiveSQL, SubagentSQL
    from sql import connect as sql_connect


def context_session(db_path: Path, session_id: str, *, child: str | None = None) -> ContextSession | None:
    """The `sessions context` header row of the session `session_id` names (a full id or a prefix, as
    `resolve_session_id` resolves it; AmbiguousSessionId propagates), or None when no session matches (moved out
    of `analyzer.get_context` in A2 group 0). With `child` (an agent id, A2 D8) the row's `file_path` is that
    subagent's transcript, and None when the session has no such child."""
    conn = sql_connect(db_path)
    try:
        resolved = resolve_session_id(conn, session_id)
        row = None if resolved is None else conn.execute(AnalyzerSQL.context_session, (resolved,)).fetchone()
        child_path: str | None = None
        if row is not None and child is not None:
            found = conn.execute(SubagentSQL.child_file, (f"{resolved}/{child}",)).fetchone()
            child_path = None if found is None else str(found[0])
    finally:
        conn.close()
    if row is None or (child is not None and child_path is None):
        return None
    info = row_as(ContextSession, row)
    return dataclasses.replace(info, file_path=child_path) if child_path else info


@contextmanager
def readable(
    db_path: Path,
    file_path: str | Path | None,
    archive_dir: Path | None = None,
    *,
    quiet: bool = False,
    child: bool = False,
) -> Generator[Path | None, None, None]:
    """A plain path to read the transcript at file_path from: the source if it exists; otherwise its archive copy
    decompressed into a temp folder as `<tmp>/<project-dir>/<session_id>.jsonl` with the source's mtime (so a parse
    sees the same stem, folder name, size and hash), deleted on exit; otherwise None. `archive_dir` defaults to
    the configured one. A copy that can't be read counts as none and prints one stderr line, unless `quiet` (the
    indexer's rebuild, which counts it as an error instead). Only a transcript's copy qualifies; with `child` (the
    subagent indexer, A2 D5) a subagent transcript's copy or its metadata's does too."""
    if not file_path or Path(file_path).exists():
        yield Path(file_path) if file_path else None
        return
    row = _transcript_row(db_path, str(file_path), child=child)
    if row is None:
        yield None
        return
    folder = Path(tempfile.mkdtemp(prefix="session-index-"))
    try:
        yield _decompress(row, archive_dir or config.get_archive_dir(), folder, quiet)
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def _is_child_file(source_path: str) -> bool:
    """A path in a `<session_id>/subagents/` folder named `agent-<id>.jsonl` or `agent-<id>.meta.json`."""
    path = Path(source_path)
    return (
        path.parent.name == "subagents"
        and path.name.startswith("agent-")
        and path.name.endswith((".jsonl", ".meta.json"))
    )


def _transcript_row(db_path: Path, source_path: str, *, child: bool = False) -> ArchiveFile | None:
    """The transcript's `archive_files` row, read with a read-only connection. None without a DB, on a DB without
    the table (not migrated yet), with no row, or when the DB can't be read."""
    if not Path(db_path).exists():
        return None
    try:
        conn = sql_connect(f"{Path(db_path).absolute().as_uri()}?mode=ro", uri=True)
        try:
            if conn.execute(ArchiveSQL.has_archive_table).fetchone() is None:
                return None
            found = conn.execute(ArchiveSQL.file_row, (source_path,)).fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        return None
    row = None if found is None else row_as(ArchiveFile, found)
    wanted = row is not None and (row.is_transcript or (child and _is_child_file(row.source_path)))
    return row if wanted else None


def _decompress(row: ArchiveFile, archive_dir: Path, folder: Path, quiet: bool) -> Path | None:
    """Write the copy's recorded bytes (`open_copy` stops at `compressed_size`) under folder; None when the copy is
    missing or can't be read as its row describes, said on stderr unless quiet."""
    source = Path(row.source_path)
    dest = folder / source.parent.name / source.name
    dest.parent.mkdir()
    try:
        with open_copy(row, archive_dir) as chunks, dest.open("wb") as out:
            out.writelines(chunk for chunk in chunks if chunk is not None)  # None ends a member
    except (CopyError, OSError) as e:
        if not quiet:
            reason = e.strerror if isinstance(e, OSError) and e.strerror else str(e)
            print(f"sessions: archive copy unreadable: {row.archive_path} ({reason})", file=sys.stderr)
        return None
    os.utime(dest, ns=(row.source_mtime_ns, row.source_mtime_ns))
    return dest


def archived_session(
    conn: sqlite3.Connection, session_id: str | None, projects_dirs: Sequence[Path] = ()
) -> ArchivedTranscript | None:
    """The archived transcript to rebuild `session_id` from when no source file matches (D6), the id resolved as
    `index_session` resolves a file: an exact id wins, and one shorter than 36 characters is otherwise a prefix.

    First the indexed sessions: one whose own recorded path is archived. An indexed row whose path isn't is not
    found, never rebuilt from another environment's copy. With no indexed match (or several, none archived), the
    copies of sessions no pass indexed (a hook's). Raises AmbiguousSessionId when a prefix matches several sessions
    that have a copy. None for no id."""
    if not session_id or conn.execute(ArchiveSQL.has_archive_table).fetchone() is None:
        return None
    indexed = _named(session_id, [r[0] for r in conn.execute(ArchiveSQL.indexed_ids_with_prefix, (session_id,) * 2)])
    found = rows_as(ArchivedTranscript, conn.execute(ArchiveSQL.indexed_archived_transcripts, (session_id,) * 2))
    copies = [c for c in found if c.session_id in indexed]
    if len(copies) > 1:
        raise AmbiguousSessionId(session_id, [c.session_id for c in copies])
    if copies or len(indexed) == 1:
        return next(iter(copies), None)
    return _unindexed_copy(conn, session_id, projects_dirs)


def _unindexed_copy(conn: sqlite3.Connection, key: str, projects_dirs: Sequence[Path]) -> ArchivedTranscript | None:
    """The copy of the one unindexed session key names. Of several copies of that id (one per environment), the
    first in the configured projects dirs' order wins, else the first by source path."""
    found = rows_as(ArchivedTranscript, conn.execute(ArchiveSQL.unindexed_archived_transcripts, (key, key)))
    ids = _named(key, sorted({c.session_id for c in found}))
    if len(ids) > 1:
        raise AmbiguousSessionId(key, ids)
    order = [str(d) for d in projects_dirs]
    return min(
        (c for c in found if c.session_id in ids),
        key=lambda c: (order.index(c.source_env) if c.source_env in order else len(order), c.file_path),
        default=None,
    )


def _named(key: str, ids: list[str]) -> list[str]:
    """The ids key names among ids that start with it: itself when present, else all of them for a prefix (shorter
    than a full 36-character id), else none."""
    if key in ids:
        return [key]
    return [] if len(key) >= FULL_SESSION_ID_LEN else ids
