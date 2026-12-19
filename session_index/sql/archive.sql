-- Queries of session_index/archive.py and transcripts.py, loaded as session_index.sql.ArchiveSQL (A1 D2).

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

-- name: rebuild_candidates
-- Indexed sessions due a re-parse (forced, or an older parser_version) whose recorded transcript is archived (D6);
-- the caller keeps those whose file is gone. A NULL source_env (a row older than the column) takes the copy's.
SELECT s.session_id, s.file_path, COALESCE(s.source_env, a.source_env) AS source_env
FROM sessions s JOIN archive_files a ON a.source_path = s.file_path AND a.is_transcript
WHERE (? OR COALESCE(s.parser_version, 0) < ?)
ORDER BY s.session_id

-- name: indexed_ids_with_prefix
-- Indexed session ids starting with ? (compared literally).
SELECT session_id FROM sessions WHERE substr(session_id, 1, length(?)) = ? ORDER BY session_id

-- name: indexed_archived_transcripts
-- Indexed sessions whose id starts with ? (compared literally) and whose own recorded transcript path is archived.
SELECT s.session_id, s.file_path, COALESCE(s.source_env, a.source_env) AS source_env
FROM sessions s JOIN archive_files a ON a.source_path = s.file_path AND a.is_transcript
WHERE substr(s.session_id, 1, length(?)) = ?
ORDER BY s.session_id

-- name: unindexed_archived_transcripts
-- Archived transcripts of sessions not indexed (a hook's copy no pass reached) whose id starts with ?.
SELECT a.session_id, a.source_path AS file_path, a.source_env FROM archive_files a
WHERE a.is_transcript AND substr(a.session_id, 1, length(?)) = ?
  AND NOT EXISTS (SELECT 1 FROM sessions s WHERE s.session_id = a.session_id)
ORDER BY a.session_id, a.source_path
