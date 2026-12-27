"""Records for archive.py, transcripts.py and archive_admin.py: one `archive_files` row (A1 D2), the archived
transcripts a rebuild reads (D6), and what `archive status`, `verify` and pruning read and find (D7, D8)."""

from __future__ import annotations

from dataclasses import dataclass

from .base import TextEnum


@dataclass(frozen=True, slots=True, kw_only=True)
class ArchiveFile:
    """One archived source file and its gzip copy (an `archive_files` row)."""

    source_path: str  # absolute; for a transcript, as stored in sessions.file_path
    session_id: str
    source_env: str  # the projects-dir path, as sessions.source_env
    is_transcript: int  # 1 for the session's transcript, 0 for a sidecar file
    archive_path: str  # relative to archive_dir
    archive_ino: int  # the copy's inode
    source_size: int  # the bytes actually copied
    source_mtime_ns: int
    sha256: str  # the hash chain over the members' decompressed bytes (D3), lowercase hex
    members: int  # gzip members in the copy
    tail_offset: int  # where the last 4 KB copied start
    tail_sha256: str  # their SHA-256
    compressed_size: int  # the copy's valid length; bytes past it are an unfinished append
    archived_at: str


@dataclass(frozen=True, slots=True, kw_only=True)
class RebuildCandidate:
    """An indexed session due a re-parse whose recorded transcript is archived (D6): a `rebuild_candidates` row."""

    session_id: str
    file_path: str  # sessions.file_path, also the copy's source_path
    source_env: str  # sessions.source_env, or the copy's when the row predates the column


@dataclass(frozen=True, slots=True, kw_only=True)
class ArchivedTranscript:
    """The archived transcript `index_session` rebuilds a session from (D6)."""

    session_id: str
    file_path: str  # the copy's source_path
    source_env: str


@dataclass(frozen=True, slots=True, kw_only=True)
class StatusFile:
    """One line of `archive status`'s query (D7): an archived file, or an indexed session with no copy at its path."""

    session_id: str
    source_env: str | None  # None for an indexed row older than the column
    file_path: str | None  # the source path; None for an indexed row without one
    is_transcript: int  # 1 for a transcript (every indexed row without a copy), 0 for a sidecar file
    source_size: int | None  # the bytes copied; None for an indexed session with no copy
    compressed_size: int | None  # None for an indexed session with no copy
    indexed: int  # 1 when sessions has a row at this transcript path (D6's join), else 0


@dataclass(frozen=True, slots=True, kw_only=True)
class PruneCandidate:
    """An archived session whose last activity is before the cutoff (D8): a `prune_candidates` row. It is pruned
    only once every one of its transcripts' sources is gone."""

    source_env: str
    session_id: str


class CopyState(TextEnum):
    """What `archive verify` found for one copy (D7)."""

    OK = "ok"
    PENDING = "pending"  # the copy matches its row, and its source changed since
    MISMATCH = "mismatch"
    UNREADABLE = "unreadable"
    MISSING = "missing"
