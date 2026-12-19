-- Queries of session_index/archive.py, loaded as session_index.sql.ArchiveSQL (A1 D2).

-- name: has_archive_table
-- Whether the DB has reached schema step 15; a copier on an older DB writes copies without rows.
SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'archive_files'

-- name: file_row
SELECT source_path, session_id, source_env, is_transcript, archive_path, archive_ino, source_size,
       source_mtime_ns, sha256, members, tail_offset, tail_sha256, compressed_size, archived_at
FROM archive_files WHERE source_path = ?

-- name: has_copy_at
SELECT 1 FROM archive_files WHERE archive_path = ?

-- name: upsert_file
INSERT INTO archive_files (source_path, session_id, source_env, is_transcript, archive_path, archive_ino,
                           source_size, source_mtime_ns, sha256, members, tail_offset, tail_sha256,
                           compressed_size, archived_at)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(source_path) DO UPDATE SET
    session_id = excluded.session_id,
    source_env = excluded.source_env,
    is_transcript = excluded.is_transcript,
    archive_path = excluded.archive_path,
    archive_ino = excluded.archive_ino,
    source_size = excluded.source_size,
    source_mtime_ns = excluded.source_mtime_ns,
    sha256 = excluded.sha256,
    members = excluded.members,
    tail_offset = excluded.tail_offset,
    tail_sha256 = excluded.tail_sha256,
    compressed_size = excluded.compressed_size,
    archived_at = excluded.archived_at
