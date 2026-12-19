"""Records for archive.py: one `archive_files` row (A1 D2)."""

from __future__ import annotations

from dataclasses import dataclass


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
