"""`sessions archive status`, `sessions archive verify` and pruning (A1 D7, D8).

`status` is one query plus a `stat` per transcript. `verify` reads each copy member by member through
`archive_store.open_copy`, recomputes its hash chain and member count, and compares it with its source when that is
unchanged since its row; it changes the archive only with `--recompress` or `--repair`. Neither migrates: without
`archive_files` (a DB no writer has migrated yet) the archive reads as empty, and the two flags have nothing to act
on. `prune` runs after each index pass's walk, only when `archive_keep_days` is set.
"""

from __future__ import annotations

import errno
import os
import sqlite3
import time
from collections import Counter
from collections.abc import Iterable
from contextlib import ExitStack, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

try:
    from . import archive
    from .archive_store import COPY_ERRORS_LOG, CopyError, HashChain, file_lock, log_problems, open_copy
    from .records import ArchiveFile, CopyState, PruneCandidate, StatusFile, row_as, rows_as
    from .sql import ArchiveSQL
    from .sql import connect as sql_connect
except ImportError:  # script mode: session_index/ itself on sys.path
    import archive
    from archive_store import COPY_ERRORS_LOG, CopyError, HashChain, file_lock, log_problems, open_copy
    from records import ArchiveFile, CopyState, PruneCandidate, StatusFile, row_as, rows_as
    from sql import ArchiveSQL
    from sql import connect as sql_connect

DAY_SECONDS = 86400
FLAGGED = (CopyState.MISMATCH, CopyState.UNREADABLE, CopyState.MISSING)
GONE = (errno.ENOENT, errno.ENOTDIR)  # what os.stat raises for a file that is gone, not merely unreadable
DIFFERS = "differs from its unchanged source"
OUTSIDE = "resolves outside the archive dir; not pruned"


@dataclass(frozen=True, slots=True, kw_only=True)
class _Check:
    """What verify found for one copy."""

    row: ArchiveFile  # the row it was checked against (re-read once if the copy was replaced meanwhile)
    state: CopyState
    reason: str | None  # why it's flagged; None when it passed


# -- the DB ---------------------------------------------------------------------------------


def _open(db_path: Path, *, write: bool) -> sqlite3.Connection | None:
    """A connection that never creates, migrates or (read-only) writes the DB; None when the DB or its
    `archive_files` table doesn't exist."""
    if not db_path.exists():
        return None
    conn = sql_connect(f"{db_path.absolute().as_uri()}?mode={'rw' if write else 'ro'}", uri=True)
    if conn.execute(ArchiveSQL.has_archive_table).fetchone() is None:
        conn.close()
        return None
    return conn


def _row(conn: sqlite3.Connection, source_path: str) -> ArchiveFile | None:
    found = conn.execute(ArchiveSQL.file_row, (source_path,)).fetchone()
    return None if found is None else row_as(ArchiveFile, found)


# -- status ---------------------------------------------------------------------------------


def status(db_path: Path, archive_dir: Path) -> None:
    """Print the archive's counts and sizes, what needs attention, and the copy-errors log's size and latest line."""
    for label, value in status_lines(_status_files(db_path), archive_dir):
        print(f"{label + ':':26s}{value}" if label != "Archive" else f"Archive: {value}")


def _status_files(db_path: Path) -> list[StatusFile]:
    """status_files' rows; on a DB without `archive_files`, every indexed session as having no copy."""
    if not db_path.exists():
        return []
    conn = sql_connect(f"{db_path.absolute().as_uri()}?mode=ro", uri=True)
    try:
        archived = conn.execute(ArchiveSQL.has_archive_table).fetchone() is not None
        query = ArchiveSQL.status_files if archived else ArchiveSQL.status_files_unarchived
        return rows_as(StatusFile, conn.execute(query))
    finally:
        conn.close()


def status_lines(files: list[StatusFile], archive_dir: Path) -> list[tuple[str, str]]:
    """(label, value) for each line `status` prints."""
    copies = [f for f in files if f.source_size is not None]
    transcripts = [f for f in copies if f.is_transcript]
    sizes = {f.file_path: _size_on_disk(f.file_path) for f in files if f.is_transcript}
    raw = sum(f.source_size or 0 for f in copies)
    packed = sum(f.compressed_size or 0 for f in copies)
    envs = Counter(f.session_id for f in transcripts)
    errors = _log_lines(archive_dir / COPY_ERRORS_LOG)
    lines = [
        ("Archive", str(archive_dir)),
        ("Sessions", str(len({f.session_id for f in copies}))),
        ("Files", str(len(copies))),
        ("Raw size", human_size(raw)),
        ("Compressed size", human_size(packed) + (f" ({raw / packed:.1f}x)" if packed else "")),
        ("No source left", str(sum(1 for f in transcripts if f.indexed and sizes[f.file_path] is None))),
        ("Shrunk transcripts", str(sum(1 for f in transcripts if _shrunk(sizes[f.file_path], f)))),
        ("Archived more than once", str(sum(1 for n in envs.values() if n > 1))),
        ("No source or copy", str(sum(1 for f in files if f.source_size is None and sizes[f.file_path] is None))),
        ("Copy errors", str(len(errors))),
    ]
    return lines + ([("Latest error", errors[-1])] if errors else [])


def _shrunk(size: int | None, copied: StatusFile) -> bool:
    """A transcript still on disk that is now shorter than what was copied (D3's shrink rule)."""
    return size is not None and copied.source_size is not None and size < copied.source_size


def _size_on_disk(path: str | None) -> int | None:
    """The file's size, or None when it's gone (or the row has no path)."""
    if not path:
        return None
    try:
        return os.stat(path).st_size
    except OSError:
        return None


def _log_lines(log: Path) -> list[str]:
    try:
        return log.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []


def human_size(n: int) -> str:
    """Bytes as B, KB, MB, GB or TB (powers of 1024), one decimal past B."""
    if n < 1024:
        return f"{n} B"
    value, unit = n / 1024, "KB"
    for bigger in ("MB", "GB", "TB"):
        if value < 1024:
            break
        value, unit = value / 1024, bigger
    return f"{value:.1f} {unit}"


# -- verify ---------------------------------------------------------------------------------


def verify(db_path: Path, archive_dir: Path, *, recompress: bool = False, repair: bool = False) -> int:
    """Check every copy (D7), print each flagged one and a summary, then recompress or repair if asked. Returns the
    exit code: 1 when a copy is still flagged (or a recompression failed), else 0."""
    conn = _open(db_path, write=recompress or repair)
    if conn is None:
        print(_summary([]))
        return 0
    try:
        rows = rows_as(ArchiveFile, conn.execute(ArchiveSQL.all_files))
        checks = [c for c in (_check(conn, r, archive_dir) for r in rows) if c is not None]
        flagged = [c for c in checks if c.state in FLAGGED]
        for c in flagged:
            print(f"{c.state}: {c.row.archive_path} ({c.reason})")
        print(_summary(checks))
        failed = _recompress(conn, checks, archive_dir) if recompress else 0
        repaired = _repair(conn, flagged, archive_dir) if repair else 0
    finally:
        conn.close()
    return 1 if failed or len(flagged) > repaired else 0


def _summary(checks: list[_Check]) -> str:
    n = Counter(c.state for c in checks)
    return (
        f"Verified {len(checks)} copies: {n[CopyState.OK]} ok, {n[CopyState.PENDING]} pending, "
        f"{n[CopyState.MISMATCH]} mismatched, {n[CopyState.UNREADABLE]} unreadable, {n[CopyState.MISSING]} missing"
    )


def _check(conn: sqlite3.Connection, row: ArchiveFile, archive_dir: Path) -> _Check | None:
    """Check one copy; if it turns out replaced (another inode than its row's), re-read the row and check it once
    more. None when the row is gone by then."""
    found = _check_once(row, archive_dir)
    try:
        ino = (archive_dir / row.archive_path).stat().st_ino
    except OSError:
        return found
    if ino == row.archive_ino:
        return found
    again = _row(conn, row.source_path)
    return None if again is None else _check_once(again, archive_dir)


def _check_once(row: ArchiveFile, archive_dir: Path) -> _Check:
    source = _source_state(row)
    with ExitStack() as stack:
        try:
            src = stack.enter_context(open(row.source_path, "rb")) if source is CopyState.OK else None
        except OSError as e:  # changed since its stat: gone, or no longer readable
            source, src = (None if e.errno in GONE else CopyState.UNREADABLE), None
        if source is CopyState.UNREADABLE:
            return _Check(row=row, state=source, reason=f"its source can't be read: {row.source_path}")
        return _check_copy(row, archive_dir, src, source)


def _check_copy(row: ArchiveFile, archive_dir: Path, src: BinaryIO | None, source: CopyState | None) -> _Check:
    """Read the copy against its row and, when `src` is open, its unchanged source. A source that moved during the
    read (a live session) makes the copy pending rather than a mismatch."""
    state, reason = CopyState.PENDING if source is CopyState.PENDING else CopyState.OK, None
    try:
        reason = _mismatch(row, *_read(row, archive_dir, src))
    except FileNotFoundError:
        state, reason = CopyState.MISSING, "no such file"
    except (CopyError, OSError) as e:
        state = CopyState.UNREADABLE
        reason = e.strerror if isinstance(e, OSError) and e.strerror else str(e)
    if src is not None and reason in (None, DIFFERS) and _source_state(row) is not CopyState.OK:
        return _Check(row=row, state=CopyState.PENDING, reason=None)
    if reason is not None and state not in FLAGGED:
        state = CopyState.MISMATCH
    return _Check(row=row, state=state, reason=reason)


def _source_state(row: ArchiveFile) -> CopyState | None:
    """OK when the source's size and mtime equal the row's, PENDING when it changed since, None when it's gone
    (ENOENT, ENOTDIR), UNREADABLE when it can't be stat'ed otherwise."""
    try:
        st = os.stat(row.source_path)
    except OSError as e:
        return None if e.errno in GONE else CopyState.UNREADABLE
    unchanged = (st.st_size, st.st_mtime_ns) == (row.source_size, row.source_mtime_ns)
    return CopyState.OK if unchanged else CopyState.PENDING


def _read(row: ArchiveFile, archive_dir: Path, source: BinaryIO | None) -> tuple[HashChain, int, bool]:
    """Read the copy through open_copy: its hash chain, its decompressed length, and whether it differs from the
    first bytes of `source` (False when there's none to compare). Bytes the source gained meanwhile aren't read."""
    chain, size, differs = HashChain(), 0, False
    with open_copy(row, archive_dir) as stream:
        for chunk in chain.feed(stream):
            size += len(chunk)
            differs = differs or (source is not None and source.read(len(chunk)) != chunk)
    return chain, size, differs


def _mismatch(row: ArchiveFile, chain: HashChain, size: int, differs: bool) -> str | None:
    """Why a copy read in full doesn't match its row or its unchanged source; None when it does."""
    checks = (
        (chain.hexdigest() != row.sha256, "doesn't match its recorded hash chain"),
        (chain.members != row.members, f"{chain.members} members, {row.members} recorded"),
        (size != row.source_size, f"{size} bytes, {row.source_size} recorded"),
        (differs, DIFFERS),
    )
    return next((why for bad, why in checks if bad), None)


def _recompress(conn: sqlite3.Connection, checks: Iterable[_Check], archive_dir: Path) -> int:
    """Rewrite each multi-member copy that passed as one member (D3); print how many. Returns the failures."""
    done = failed = 0
    for c in checks:
        if c.state in FLAGGED or c.row.members < 2:
            continue
        try:
            problem = archive.recompress(conn, c.row, archive_dir)
        except (CopyError, OSError) as e:
            problem = f"{c.row.archive_path}: {e}"
        if problem is not None:
            print(f"recompress failed: {problem}")
            failed += 1
        elif (now := _row(conn, c.row.source_path)) is not None and now.members == 1:
            done += 1
    print(f"Recompressed {done} {'copy' if done == 1 else 'copies'}")
    return failed


def _repair(conn: sqlite3.Connection, flagged: list[_Check], archive_dir: Path) -> int:
    """A full copy of each flagged file whose source exists unchanged since its row; print and return how many."""
    repaired = 0
    for c in flagged:
        if _source_state(c.row) is not CopyState.OK:
            continue
        try:
            archive.recopy(conn, c.row, archive_dir)
        except OSError as e:
            print(f"repair failed: {c.row.archive_path} ({e.strerror or e})")
            continue
        repaired += _row(conn, c.row.source_path) != c.row
    print(f"Repaired {repaired} of {len(flagged)} flagged copies")
    return repaired


# -- pruning --------------------------------------------------------------------------------


def prune(conn: sqlite3.Connection, archive_dir: Path, keep_days: int | None) -> list[str]:
    """Delete the copies and rows of each archived session, per environment, whose transcripts' sources are all
    gone and whose last activity is more than keep_days ago (D8). Nothing without keep_days (an integer of at least
    1), on a DB without `archive_files`, or when archive_dir is missing (an unmounted volume isn't recreated). Never
    raises; returns the problem lines, each appended to the copy-errors log unless it already holds that line."""
    if keep_days is None or keep_days < 1:
        return []
    if not archive_dir.is_dir():
        return [f"{archive_dir}: archive dir missing; nothing pruned"]  # logging would recreate it
    try:
        problems = _prune(conn, archive_dir, int(time.time()) - keep_days * DAY_SECONDS)
    except Exception as e:  # the archive must never break indexing; the next pass retries
        problems = [f"prune: {e!r}"]
    logged = {ln.partition(" ")[2] for ln in _log_lines(archive_dir / COPY_ERRORS_LOG)}
    with suppress(Exception):
        log_problems(archive_dir, [p for p in problems if " ".join(p.split()) not in logged])
    return problems


def _prune(conn: sqlite3.Connection, archive_dir: Path, cutoff: int) -> list[str]:
    """Prune each due session, each in its own try. A projects dir that can't be reached, or holds no transcript
    at all (present but empty: a mount point, a sync gap), is skipped whole with one problem line, so that its
    sessions don't all look gone."""
    if conn.execute(ArchiveSQL.has_archive_table).fetchone() is None:
        return []
    found = rows_as(PruneCandidate, conn.execute(ArchiveSQL.prune_candidates, (cutoff,)))
    usable = {env: _env_problem(env) for env in {c.source_env for c in found}}
    problems = [why for why in usable.values() if why is not None]
    for c in found:
        if usable[c.source_env] is not None:
            continue
        try:
            problems += _prune_session(conn, c, archive_dir)
        except Exception as e:  # one session's failure never stops the others
            problems.append(f"{c.source_env}: {c.session_id}: prune: {e!r}")
    return problems


def _env_problem(source_env: str) -> str | None:
    """Why a projects dir's sessions can't be judged gone: it can't be reached, or holds no `*/*.jsonl`."""
    try:
        os.stat(source_env)
    except OSError:
        return f"{source_env}: projects dir can't be reached; nothing in it pruned"
    if next(Path(source_env).glob("*/*.jsonl"), None) is None:
        return f"{source_env}: projects dir holds no transcripts; nothing in it pruned"
    return None


def _session_problem(conn: sqlite3.Connection, c: PruneCandidate, files: list[ArchiveFile]) -> str | None:
    """Why a due session isn't pruned: "" while any of its transcripts' sources exists (a session moved within its
    environment), or the transcript its sessions row records in this environment does (one no copy has yet); else a
    problem line when a source can't be checked or its project folder is gone; None when it can be pruned."""
    sources = [f.source_path for f in files if f.is_transcript]
    indexed = conn.execute(ArchiveSQL.indexed_path, (c.session_id,)).fetchone()
    if indexed is not None and Path(indexed[0]).is_relative_to(c.source_env):
        sources.append(indexed[0])
    states = {_gone(p) for p in sources}
    if CopyState.UNREADABLE in states:
        return f"{c.source_env}: {c.session_id}: a transcript's source can't be checked; not pruned"
    if states != {None}:
        return ""
    if any(not Path(p).parent.is_dir() for p in sources):
        return f"{c.source_env}: {c.session_id}: its project folder is gone; not pruned"
    return None


def _gone(path: str) -> CopyState | None:
    """None when path is gone (ENOENT, ENOTDIR), UNREADABLE when it can't be stat'ed otherwise, else OK."""
    try:
        os.stat(path)
    except OSError as e:
        return None if e.errno in GONE else CopyState.UNREADABLE
    return CopyState.OK


def _prune_session(conn: sqlite3.Connection, c: PruneCandidate, archive_dir: Path) -> list[str]:
    """Unlink the session's copies, each under its file lock and only while its row is the one read, then delete
    those rows (each only if still unchanged), then remove the folders left empty. A copy whose path resolves
    outside archive_dir is skipped, row and all. Returns problem lines."""
    files = rows_as(ArchiveFile, conn.execute(ArchiveSQL.session_files, (c.source_env, c.session_id)))
    why = _session_problem(conn, c, files)
    if why is not None:
        return [why] if why else []
    root = archive_dir.resolve()
    gone: list[ArchiveFile] = []
    problems: list[str] = []
    for row in files:
        copy = (archive_dir / row.archive_path).resolve()
        if copy == root or not copy.is_relative_to(root):
            problems.append(f"{row.archive_path}: {OUTSIDE}")
            continue
        with file_lock(copy):
            if _key(_row(conn, row.source_path)) == _key(row):
                copy.unlink(missing_ok=True)
                gone.append(row)
    delete_rows(conn, gone)
    for row in gone:
        _remove_empty((archive_dir / row.archive_path).resolve().parent, root)
    return problems


def _key(row: ArchiveFile | None) -> tuple[int, int, int] | None:
    return None if row is None else (row.source_size, row.source_mtime_ns, row.archive_ino)


def delete_rows(conn: sqlite3.Connection, rows: list[ArchiveFile]) -> None:
    """Delete the rows of copies already unlinked, each only if unchanged since, in one commit (D8: a crash before
    it leaves rows the next prune retries)."""
    conn.executemany(
        ArchiveSQL.delete_file, [(r.source_path, r.source_size, r.source_mtime_ns, r.archive_ino) for r in rows]
    )
    conn.commit()


def _remove_empty(folder: Path, root: Path) -> None:
    """Remove folder and each parent left empty, up to but never including root. A folder still holding `.lock`
    files stays: deleting a lock file is never safe against a copier holding it (D8)."""
    while folder != root and folder.is_relative_to(root):
        try:
            folder.rmdir()
        except OSError:  # not empty (lock files, other copies), or already gone
            return
        folder = folder.parent
