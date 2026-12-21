-- session_index/footprint.py's queries (A3 D8). Read only: the readers never migrate the DB.

-- name: has_footprint_table
-- Whether the DB has reached schema step 18.
SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'session_turns'

-- name: turns_of
SELECT turn, ts, input_tokens + cache_read_tokens + cache_creation_tokens AS context_tokens
FROM session_turns
WHERE session_id = ?
ORDER BY turn

-- name: pieces_of
SELECT turn, kind, name, size
FROM session_footprint
WHERE session_id = ?
ORDER BY seq
