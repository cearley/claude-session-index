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

-- name: by_group
-- `sessions footprint --by` (A3 D8): {group_col} and {rows} from footprint.py's whitelisted map, {owner} the
-- table or, with --agents, its rows with a child key's counted as its session's (search_filters.OWNER_FILLS).
-- A row whose session_id isn't a sessions row (a child key, without --agents) drops out at the join.
SELECT {group_col} AS label, SUM(fp.size) AS size, COUNT(*) AS pieces, COUNT(DISTINCT fp.session_id) AS session_count
FROM {owner} fp
JOIN sessions s ON s.session_id = fp.session_id
WHERE {rows} AND {where}
GROUP BY label
ORDER BY size DESC, label
LIMIT ?
