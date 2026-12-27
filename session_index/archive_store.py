"""The raw archive's on-disk format and its one reader (A1 D1, D3).

Copies sit under `<archive_dir>/<env>-<hash8>/<project-dir>/`, folders 0700 and files 0600, each a gzip stream of
one or more members whose hash chain its `archive_files` row records. `open_copy` reads a copy only up to its row's
`compressed_size`; `file_lock` is the per-copy lock every copier holds for file I/O. The copy engine is archive.py.
"""

from __future__ import annotations

import fcntl
import hashlib
import os
import tempfile
import zlib
from collections.abc import Generator, Iterable, Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import BinaryIO

try:
    from .records import ArchiveFile
    from .search_filters import env_name
except ImportError:  # script mode: session_index/ itself on sys.path
    from records import ArchiveFile
    from search_filters import env_name

TMP_PREFIX = ".tmp-"
LOCK_SUFFIX = ".lock"
COPY_ERRORS_LOG = ".copy-errors.log"
COPY_ERRORS_KEPT = 200
CHUNK = 1 << 16
_GZIP_WBITS = 31  # zlib's gzip container


class CopyError(Exception):
    """A copy that can't be read as its row describes: replaced since, shorter, or not valid gzip."""


class HashChain:
    """The hash chain over a copy's members (D3): H1 = sha256(d1), Hk = sha256(Hk-1 || sha256(dk))."""

    def __init__(self) -> None:
        self.digest: bytes | None = None
        self.members = 0
        self._member = hashlib.sha256()

    def feed(self, stream: Iterable[bytes | None]) -> Iterator[bytes]:
        """Pass `open_copy`'s chunks through, hashing them; None ends a member."""
        for chunk in stream:
            if chunk is None:
                member = self._member.digest()
                self.digest = member if self.digest is None else hashlib.sha256(self.digest + member).digest()
                self.members += 1
                self._member = hashlib.sha256()
            else:
                self._member.update(chunk)
                yield chunk

    def hexdigest(self) -> str:
        return self.digest.hex() if self.digest is not None else ""


def env_folder(source_env: str) -> str:
    """`<env_name>-<hash8>`: one projects dir's folder in the archive (D1)."""
    return f"{env_name(source_env)}-{hashlib.sha256(source_env.encode()).hexdigest()[:8]}"


def is_temp(name: str) -> bool:
    """A copier's temp file (`.tmp-<random>`), as opposed to a copy or a lock file."""
    return name.startswith(TMP_PREFIX) and not name.endswith((".gz", LOCK_SUFFIX))


@contextmanager
def open_copy(row: ArchiveFile, archive_dir: Path) -> Generator[Iterator[bytes | None], None, None]:
    """The one reader of a copy (D3): its decompressed bytes, read only up to `compressed_size`, as chunks with a
    None after each member's last one. Raises CopyError when the file isn't the row's (another inode) or isn't
    valid gzip up to that length, and FileNotFoundError when it's missing."""
    with open(archive_dir / row.archive_path, "rb") as f:
        if os.fstat(f.fileno()).st_ino != row.archive_ino:
            raise CopyError(f"{row.archive_path}: replaced since its row was written")
        yield _members(f, row.compressed_size)


def _members(f: BinaryIO, limit: int) -> Iterator[bytes | None]:
    """Decompress the first `limit` bytes of f, member by member, yielding None after each member."""
    left, data, inside = limit, b"", False
    d = zlib.decompressobj(_GZIP_WBITS)
    while data or left:
        if not data:
            data = f.read(min(CHUNK, left))
            if not data:
                raise CopyError("shorter than its recorded length")
            left -= len(data)
        try:
            out = d.decompress(data)
        except zlib.error as e:
            raise CopyError(f"not valid gzip: {e}") from e
        data, inside = b"", True
        if out:
            yield out
        if d.eof:
            yield None
            data, d, inside = d.unused_data, zlib.decompressobj(_GZIP_WBITS), False
    if inside:
        raise CopyError("ends inside a gzip member")


@contextmanager
def file_lock(copy: Path) -> Generator[None, None, None]:
    """Hold the flock on `<copy>.lock`, which covers all file I/O on that copy (D3)."""
    make_dirs(copy.parent)
    fd = os.open(copy.with_name(copy.name + LOCK_SUFFIX), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def make_dirs(folder: Path) -> None:
    """Create folder and any missing parents, each 0700. A folder that already exists, such as an `archive_dir`
    the user made, keeps its mode."""
    missing: list[Path] = []
    while not folder.exists():
        missing.append(folder)
        folder = folder.parent
    for path in reversed(missing):
        path.mkdir(mode=0o700, exist_ok=True)


def fsync_dir(folder: Path) -> None:
    fd = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def log_problems(archive_dir: Path, problems: list[str]) -> None:
    """Append one timestamped line per problem to `<archive_dir>/.copy-errors.log`, keeping its last 200 lines
    (D4). Shared by the index pass and the background copier; `archive status` reports it."""
    if not problems:
        return
    log = archive_dir / COPY_ERRORS_LOG
    stamp = datetime.now().isoformat(timespec="seconds")
    new = [f"{stamp} {' '.join(p.split())}" for p in problems]
    with file_lock(log):
        try:
            old = log.read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            old = []
        fd, name = tempfile.mkstemp(prefix=TMP_PREFIX, dir=archive_dir)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write("".join(f"{ln}\n" for ln in (old + new)[-COPY_ERRORS_KEPT:]))
        os.replace(name, log)
