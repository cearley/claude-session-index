-- Queries of session_index/archive.py, transcripts.py and archive_admin.py, loaded as
-- session_index.sql.ArchiveSQL (A1 D2).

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

-- name: status_files
-- `archive status` (D7): every archived file, flagged when sessions has a row at its path (D6's join), then every
-- indexed session with no copy at its recorded path. The caller stats each transcript.
SELECT a.session_id, a.source_env, a.source_path AS file_path, a.is_transcript, a.source_size, a.compressed_size,
       EXISTS (SELECT 1 FROM sessions s WHERE s.file_path = a.source_path) AS indexed
FROM archive_files a
UNION ALL
SELECT s.session_id, s.source_env, s.file_path, 1, NULL, NULL, 1 FROM sessions s
WHERE NOT EXISTS (SELECT 1 FROM archive_files a WHERE a.source_path = s.file_path AND a.is_transcript)
ORDER BY 1, 2, 3

-- name: status_files_unarchived
-- status_files on a DB without archive_files (not migrated yet): every indexed session, none with a copy.
SELECT session_id, source_env, file_path, 1 AS is_transcript, NULL AS source_size, NULL AS compressed_size,
       1 AS indexed
FROM sessions ORDER BY 1, 2, 3

-- name: all_files
SELECT source_path, session_id, source_env, is_transcript, archive_path, archive_ino, source_size,
       source_mtime_ns, sha256, members, tail_offset, tail_sha256, compressed_size, archived_at
FROM archive_files ORDER BY archive_path

-- name: prune_candidates
-- Archived sessions, keyed by (source_env, session_id), whose last activity is before ? (Unix seconds) (D8): per
-- transcript, the later of the end_time of the sessions row recorded at its path (D6's join) and the copy's
-- source_mtime_ns, then the latest per session. The caller keeps those whose sources are all gone.
SELECT a.source_env, a.session_id
FROM archive_files a LEFT JOIN sessions s ON s.file_path = a.source_path
WHERE a.is_transcript
GROUP BY a.source_env, a.session_id
HAVING MAX(max(COALESCE(CAST(strftime('%s', s.end_time) AS INTEGER), 0), a.source_mtime_ns / 1000000000)) < ?
ORDER BY a.source_env, a.session_id

-- name: indexed_path
-- The transcript path the sessions row records for a session id, if any.
SELECT file_path FROM sessions WHERE session_id = ?

-- name: session_files
SELECT source_path, session_id, source_env, is_transcript, archive_path, archive_ino, source_size,
       source_mtime_ns, sha256, members, tail_offset, tail_sha256, compressed_size, archived_at
FROM archive_files WHERE source_env = ? AND session_id = ? ORDER BY archive_path

-- name: delete_file
-- A pruned copy's row, only while it is still the row the prune read (D3's started-from key).
DELETE FROM archive_files WHERE source_path = ? AND source_size = ? AND source_mtime_ns = ? AND archive_ino = ?
