"""The raw archive (A1): a byte-exact gzip copy of every file of every session on disk.

Copies mirror the source tree under `<archive_dir>/<env>-<hash8>/<project-dir>/` (D1), one `archive_files` row each
(D2). `sweep_session` brings one session's copies up to date (D3): a full copy streamed into a temp file that
replaces the old one, an append of a grown `.jsonl` file's new bytes as one more gzip member, or nothing. A
per-copy `fcntl.flock` covers all file I/O on a copy, `BEGIN IMMEDIATE` only the row check and update, and every
copier lands its work only if the row is still the one it started from. The format and the reader are in
archive_store.py, and the hooks' background copier, which calls `sweep_session`, in archive_spawn.py. Source
files are only ever opened for reading. `rebuild_candidates` lists the rows a pass rebuilds from their copies (D6).
"""

from __future__ import annotations

import gzip
import hashlib
import os
import sqlite3
import stat
import tempfile
import time
from collections.abc import Generator, Iterable, Iterator, Set
from contextlib import contextmanager, suppress
from dataclasses import astuple, dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import BinaryIO

try:
    from .archive_store import (
        CHUNK,
        TMP_PREFIX,
        HashChain,
        env_folder,
        file_lock,
        fsync_dir,
        is_temp,
        log_problems,
        make_dirs,
        open_copy,
    )
    from .parsing import PARSER_VERSION
    from .records import ArchiveFile, RebuildCandidate, row_as, rows_as
    from .sql import ArchiveSQL
except ImportError:  # script mode: session_index/ itself on sys.path
    from archive_store import (
        CHUNK,
        TMP_PREFIX,
        HashChain,
        env_folder,
        file_lock,
        fsync_dir,
        is_temp,
        log_problems,
        make_dirs,
        open_copy,
    )
    from parsing import PARSER_VERSION
    from records import ArchiveFile, RebuildCandidate, row_as, rows_as
    from sql import ArchiveSQL

GZIP_LEVEL = 6
TAIL_BYTES = 4096
MAX_MEMBERS = 64
STALE_TMP_SECONDS = 3600


@dataclass(frozen=True, slots=True, kw_only=True)
class _Source:
    """One source file of a session, and where its copy goes."""

    path: Path
    dest: Path  # the copy, absolute
    archive_path: str  # the copy, relative to archive_dir
    session_id: str
    source_env: str
    is_transcript: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class _Written:
    """A finished, fsynced temp copy that hasn't landed yet."""

    tmp: Path
    size: int
    sha256: str
    tail_offset: int
    tail_sha256: str


def sweep_session(
    conn: sqlite3.Connection | None, transcript: Path, source_env: str, archive_dir: Path, *, sidecars: bool = True
) -> list[str]:
    """Bring one session's copies up to date (D3): its transcript and, with `sidecars`, every regular file in its
    sidecar folder; then remove stale temp files, and orphan copies in its sidecar folder. Never raises.

    With `conn` None (the hook copier on a missing or unmigrated DB) the copies are written without rows. A pass
    whose DB lacks `archive_files` (step 15 deferred on a lock) skips the sweep: its next connect migrates. Returns
    one line per file that failed or was left as it is, also appended to the copy-errors log; the next sweep retries."""
    try:
        problems = _sweep(conn, transcript, source_env, archive_dir, sidecars)
    except Exception as e:  # the archive must never break indexing
        problems = [f"{transcript}: {e!r}"]
    with suppress(Exception):  # nowhere left to report it; the next sweep retries
        log_problems(archive_dir, problems)
    return problems


def rebuild_candidates(conn: sqlite3.Connection, visited: Set[str], force: bool) -> list[RebuildCandidate]:
    """The indexed sessions due a re-parse (forced, or stamped by an older parser) whose recorded transcript is gone
    but archived at that path (D6), less those whose ids the pass's walk visited; none on a DB without
    `archive_files`."""
    if conn.execute(ArchiveSQL.has_archive_table).fetchone() is None:
        return []
    found = rows_as(RebuildCandidate, conn.execute(ArchiveSQL.rebuild_candidates, (force, PARSER_VERSION)))
    return [c for c in found if c.session_id not in visited and not Path(c.file_path).exists()]


def _sweep(
    conn: sqlite3.Connection | None, transcript: Path, source_env: str, archive_dir: Path, sidecars: bool
) -> list[str]:
    if conn is not None and conn.execute(ArchiveSQL.has_archive_table).fetchone() is None:
        return []
    problems: list[str] = []
    for source in list(_session_sources(transcript, source_env, archive_dir, sidecars)):
        try:
            problem = _sweep_file(conn, source, archive_dir)
        except Exception as e:  # one file's failure never stops the others
            problem = f"{source.path}: {e!r}"
        if problem:
            problems.append(problem)
    try:
        _clean(conn, transcript, source_env, archive_dir, sidecars)
    except Exception as e:
        problems.append(f"{transcript}: cleanup: {e!r}")
    return problems


def recompress(conn: sqlite3.Connection, row: ArchiveFile, archive_dir: Path) -> str | None:
    """Rewrite a multi-member copy as one member from its own decompressed bytes, landing as a full copy does (D3).
    Returns a problem line, leaving the copy as it is, when its hash chain or size doesn't match its row."""
    dest = archive_dir / row.archive_path
    chain = HashChain()
    # Read outside the file lock: open_copy reads only the first compressed_size bytes, which no writer changes in
    # place, and _land repeats the started-from check under the lock.
    with open_copy(row, archive_dir) as stream:
        written = _write_tmp(dest, chain.feed(stream))
    if (chain.hexdigest(), chain.members, written.size) != (row.sha256, row.members, row.source_size):
        written.tmp.unlink(missing_ok=True)
        return f"{row.archive_path}: doesn't match its recorded hash chain; left as it is"
    _land(conn, dest, row, written, replace(row, sha256=written.sha256, members=1, archived_at=_now()))
    return None


def recopy(conn: sqlite3.Connection, row: ArchiveFile, archive_dir: Path) -> None:
    """A fresh full copy of row's source over its copy (`archive verify --repair`), landing as a full copy does:
    only if the row is still `row` (D3)."""
    source = _Source(
        path=Path(row.source_path),
        dest=archive_dir / row.archive_path,
        archive_path=row.archive_path,
        session_id=row.session_id,
        source_env=row.source_env,
        is_transcript=bool(row.is_transcript),
    )
    _full_copy(conn, source, row)


# -- one file -------------------------------------------------------------------------------


def _sweep_file(db: sqlite3.Connection | None, source: _Source, archive_dir: Path) -> str | None:
    """Copy one file as D3's "what is due" says, then recompress its copy if it has too many members."""
    st = source.path.stat()
    row = _row(db, str(source.path))
    copy = _stat(source.dest)
    if db is None or row is None or copy is None or not _is_the_rows(copy, row):
        _full_copy(db, source, row)
        return None
    if (st.st_size, st.st_mtime_ns) != (row.source_size, row.source_mtime_ns):
        _update(db, source, row, st)
    row = _row(db, str(source.path))
    if row is not None and row.members > MAX_MEMBERS:
        return recompress(db, row, archive_dir)
    return None


def _update(db: sqlite3.Connection, source: _Source, row: ArchiveFile, st: os.stat_result) -> None:
    """A changed file that has a copy: append, keep a shrunk `.jsonl` file's copy, or make a full copy."""
    if source.path.suffix != ".jsonl":
        _full_copy(db, source, row)
    elif st.st_size >= row.source_size:
        old_tail = _tail_if_grown(source.path, row, st)
        if old_tail is None:
            _full_copy(db, source, row)
        else:
            _append(db, source, row, old_tail)


def _is_the_rows(copy: os.stat_result, row: ArchiveFile) -> bool:
    """The copy on disk is the one the row describes: its inode, and at least its valid length. Otherwise (a crash
    between a replace and its commit, a row-less copier's replace) it is due for a full copy (D3)."""
    return copy.st_ino == row.archive_ino and copy.st_size >= row.compressed_size


def _tail_if_grown(path: Path, row: ArchiveFile, st: os.stat_result) -> bytes | None:
    """The row's last copied bytes, read back from the source, when the file only grew since; None when it needs a
    full copy."""
    if st.st_size <= row.source_size:
        return None
    with open(path, "rb") as f:
        f.seek(row.tail_offset)
        tail = f.read(row.source_size - row.tail_offset)
    return tail if hashlib.sha256(tail).hexdigest() == row.tail_sha256 else None


def _full_copy(db: sqlite3.Connection | None, source: _Source, started: ArchiveFile | None) -> None:
    """Stream the source into a temp copy, then land it (D3's full copy)."""
    mtime_ns = source.path.stat().st_mtime_ns  # before reading
    with open(source.path, "rb") as f:
        written = _write_tmp(source.dest, iter(lambda: f.read(CHUNK), b""))
    new = ArchiveFile(
        source_path=str(source.path),
        session_id=source.session_id,
        source_env=source.source_env,
        is_transcript=int(source.is_transcript),
        archive_path=source.archive_path,
        archive_ino=0,  # set once it lands
        source_size=written.size,
        source_mtime_ns=mtime_ns,
        sha256=written.sha256,
        members=1,
        tail_offset=written.tail_offset,
        tail_sha256=written.tail_sha256,
        compressed_size=0,  # set once it lands
        archived_at=_now(),
    )
    _land(db, source.dest, started, written, new)


def _write_tmp(dest: Path, chunks: Iterable[bytes]) -> _Written:
    """Stream chunks through gzip into a fsynced temp file beside dest, hashing and counting them."""
    make_dirs(dest.parent)
    fd, name = tempfile.mkstemp(prefix=TMP_PREFIX, dir=dest.parent)
    try:
        with os.fdopen(fd, "wb") as raw:
            sha256, size, tail = _gzip_into(raw, chunks)
            raw.flush()
            os.fsync(raw.fileno())
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise
    tail_sha = hashlib.sha256(tail).hexdigest()
    return _Written(tmp=Path(name), size=size, sha256=sha256, tail_offset=size - len(tail), tail_sha256=tail_sha)


def _gzip_into(raw: BinaryIO, chunks: Iterable[bytes]) -> tuple[str, int, bytes]:
    """Write chunks to raw as one gzip member; their SHA-256, their length, and their last TAIL_BYTES bytes."""
    digest, size, tail = hashlib.sha256(), 0, b""
    with gzip.GzipFile(fileobj=raw, mode="wb", compresslevel=GZIP_LEVEL, mtime=0) as gz:
        for chunk in chunks:
            gz.write(chunk)
            digest.update(chunk)
            size += len(chunk)
            tail = (tail + chunk)[-TAIL_BYTES:]
    return digest.hexdigest(), size, tail


def _land(
    db: sqlite3.Connection | None, dest: Path, started: ArchiveFile | None, written: _Written, new: ArchiveFile
) -> None:
    """Under the file lock and one BEGIN IMMEDIATE: if the row is still `started`, replace the copy with the temp
    file, fsync the folder and write the row; otherwise drop the temp file."""
    try:
        with file_lock(dest), _transaction(db):
            if _key(_row(db, new.source_path)) != _key(started):
                return
            os.replace(written.tmp, dest)
            fsync_dir(dest.parent)
            if db is not None:
                copy = dest.stat()
                _upsert(db, replace(new, archive_ino=copy.st_ino, compressed_size=copy.st_size))
    finally:
        written.tmp.unlink(missing_ok=True)


def _append(db: sqlite3.Connection, source: _Source, row: ArchiveFile, old_tail: bytes) -> None:
    """Append the bytes the file gained as one gzip member (D3's append): compressed in memory outside any lock,
    then written and fsynced under the file lock, and the row updated only if it is still `row`."""
    st = source.path.stat()
    with open(source.path, "rb") as f:
        f.seek(row.source_size)
        new = f.read(st.st_size - row.source_size)
    if not new:
        return
    member = gzip.compress(new, compresslevel=GZIP_LEVEL, mtime=0)
    size, tail = row.source_size + len(new), (old_tail + new)[-TAIL_BYTES:]
    grown = replace(
        row,
        source_size=size,
        source_mtime_ns=st.st_mtime_ns,
        sha256=hashlib.sha256(bytes.fromhex(row.sha256) + hashlib.sha256(new).digest()).hexdigest(),
        members=row.members + 1,
        tail_offset=size - len(tail),
        tail_sha256=hashlib.sha256(tail).hexdigest(),
        compressed_size=row.compressed_size + len(member),
        archived_at=_now(),
    )
    with file_lock(source.dest):
        if _key(_row(db, row.source_path)) == _key(row):
            _write_member(db, source.dest, row, member, grown)


def _write_member(db: sqlite3.Connection, dest: Path, row: ArchiveFile, member: bytes, grown: ArchiveFile) -> None:
    """With the file lock held: cut any bytes past the valid length, append the member, fsync, then commit `grown`
    if the row is unchanged, or cut the member off again."""
    with open(dest, "r+b") as out:
        found = os.fstat(out.fileno())
        if found.st_ino != row.archive_ino or found.st_size < row.compressed_size:
            return
        out.truncate(row.compressed_size)
        out.seek(row.compressed_size)
        out.write(member)
        out.flush()
        os.fsync(out.fileno())
        with _transaction(db):
            if _key(_row(db, row.source_path)) == _key(row):
                _upsert(db, grown)
                return
        out.truncate(row.compressed_size)


# -- the session's files and folders --------------------------------------------------------


def _session_sources(transcript: Path, source_env: str, archive_dir: Path, sidecars: bool) -> Iterator[_Source]:
    """The transcript, then (with `sidecars`) each regular file in its sidecar folder, with their copies' paths."""
    sid = transcript.stem
    base = f"{env_folder(source_env)}/{transcript.parent.name}/"
    files = [(transcript, f"{transcript.name}.gz")]
    if sidecars:
        folder = transcript.parent / sid
        files += [(p, f"{sid}/{p.relative_to(folder).as_posix()}.gz") for p in _regular_files(folder)]
    for path, rel in files:
        yield _Source(
            path=path,
            dest=archive_dir / (base + rel),
            archive_path=base + rel,
            session_id=sid,
            source_env=source_env,
            is_transcript=path == transcript,
        )


def _regular_files(folder: Path) -> list[Path]:
    """Regular files under folder; symlinks (to files or folders) and special files are skipped (D3)."""
    if folder.is_symlink() or not folder.is_dir():
        return []
    found: list[Path] = []
    for root, _dirs, names in os.walk(folder, followlinks=False):
        found += [Path(root) / n for n in sorted(names) if _is_regular(Path(root) / n)]
    return found


def _is_regular(path: Path) -> bool:
    try:
        return stat.S_ISREG(path.lstat().st_mode)
    except OSError:
        return False


def _clean(db: sqlite3.Connection | None, transcript: Path, source_env: str, archive_dir: Path, sidecars: bool) -> None:
    """Delete temp files older than an hour in the folders this sweep visits, and (with a DB and `sidecars`) copies in
    the session's sidecar folder that have neither a row nor a source (D3). A copy without a row whose source still
    exists is overwritten by its next copy instead; one whose source is gone elsewhere may be a hook's only copy."""
    project = archive_dir / env_folder(source_env) / transcript.parent.name
    entries = [project / name for name in (os.listdir(project) if project.is_dir() else [])]
    side = project / transcript.stem
    if sidecars and side.is_dir():
        entries += [Path(root) / name for root, _dirs, names in os.walk(side) for name in names]
    cutoff = time.time() - STALE_TMP_SECONDS
    for path in entries:
        try:
            if is_temp(path.name) and path.lstat().st_mtime < cutoff:
                path.unlink(missing_ok=True)
            elif db is not None and path.parent != project and path.name.endswith(".gz") and _is_regular(path):
                _drop_orphan(db, path, archive_dir, transcript.parent)
        except FileNotFoundError:
            continue  # another copier removed or replaced it


def _drop_orphan(db: sqlite3.Connection, copy: Path, archive_dir: Path, source_project: Path) -> None:
    """Delete a sidecar copy that has no row and whose source is gone, checked under its file lock."""
    rel = copy.relative_to(archive_dir).as_posix()
    source = source_project / Path(*Path(rel).parts[2:]).with_suffix("")
    if source.exists():
        return  # the sweep copies it
    with file_lock(copy):
        if db.execute(ArchiveSQL.has_copy_at, (rel,)).fetchone() is None:
            copy.unlink(missing_ok=True)


# -- small helpers ---------------------------------------------------------------------------


def _row(db: sqlite3.Connection | None, source_path: str) -> ArchiveFile | None:
    if db is None:
        return None
    found = db.execute(ArchiveSQL.file_row, (source_path,)).fetchone()
    return None if found is None else row_as(ArchiveFile, found)


def _key(row: ArchiveFile | None) -> tuple[int, int, int] | None:
    """What a copier compares to tell whether the row is still the one it started from (D3)."""
    return None if row is None else (row.source_size, row.source_mtime_ns, row.archive_ino)


def _upsert(db: sqlite3.Connection, row: ArchiveFile) -> None:
    db.execute(ArchiveSQL.upsert_file, astuple(row))


@contextmanager
def _transaction(db: sqlite3.Connection | None) -> Generator[None, None, None]:
    """BEGIN IMMEDIATE ... COMMIT around the row check and update; nothing without a DB."""
    if db is None:
        yield
        return
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        db.rollback()
        raise
    db.commit()


def _stat(path: Path) -> os.stat_result | None:
    try:
        return path.stat()
    except FileNotFoundError:
        return None


def _now() -> str:
    return datetime.now().isoformat()
