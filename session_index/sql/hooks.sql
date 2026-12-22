-- session_index/hooks_cli.py's queries (A4 D6). Read only: the readers never migrate the DB. {hooks} and {guardrails}
-- are the tables or, with --agents, their rows with a child key's counted as its session's
-- (search_filters.OWNER_FILLS). A row whose session_id isn't a sessions row drops out at the join. `--name X`'s three
-- params are X, X and the pattern `X:%`; without it, all three are NULL.

-- name: has_hook_tables
-- Whether the DB has reached schema step 19.
SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'session_guardrails'

-- name: by_name
WITH activity AS (
    SELECT session_id, hook_name, outcome, NULL AS followed_by FROM {hooks} h
    UNION ALL
    SELECT session_id, hook_name, 'hit', followed_by FROM {guardrails} g WHERE kind = 'hook_block'
)
SELECT a.hook_name,
       SUM(a.outcome IN ('ran', 'error', 'cancelled')) AS runs,
       SUM(a.outcome = 'context') AS contexts,
       SUM(a.outcome = 'message') AS messages,
       SUM(a.outcome = 'hit') AS blocks,
       SUM(a.outcome = 'error') AS errors,
       SUM(a.outcome = 'cancelled') AS cancelled,
       SUM(a.outcome = 'stopped') AS stopped,
       SUM(a.followed_by IS NOT NULL) AS followed,
       COUNT(DISTINCT a.session_id) AS session_count
FROM activity a
JOIN sessions s ON s.session_id = a.session_id
WHERE (? IS NULL OR a.hook_name = ? OR a.hook_name LIKE ? ESCAPE '\') AND {where}
GROUP BY a.hook_name
ORDER BY blocks + errors DESC, runs DESC, a.hook_name

-- name: by_session
WITH activity AS (
    SELECT session_id, hook_name, outcome, NULL AS followed_by FROM {hooks} h
    UNION ALL
    SELECT session_id, hook_name, 'hit', followed_by FROM {guardrails} g WHERE kind = 'hook_block'
)
SELECT s.session_id, s.title_display, s.start_time,
       SUM(a.outcome IN ('ran', 'error', 'cancelled')) AS runs,
       SUM(a.outcome = 'hit') AS blocks,
       SUM(a.outcome = 'error') AS errors
FROM activity a
JOIN sessions s ON s.session_id = a.session_id
WHERE (? IS NULL OR a.hook_name = ? OR a.hook_name LIKE ? ESCAPE '\') AND {where}
GROUP BY s.session_id
ORDER BY s.start_time DESC, s.session_id

-- name: failing_commands
-- message is the last failure's: SQLite takes a bare column from the row MAX() picked.
SELECT h.command, h.outcome, COUNT(*) AS count, h.message, MAX(h.ts) AS last_ts
FROM {hooks} h
JOIN sessions s ON s.session_id = h.session_id
WHERE h.outcome IN ('error', 'cancelled')
  AND (? IS NULL OR h.hook_name = ? OR h.hook_name LIKE ? ESCAPE '\') AND {where}
GROUP BY h.command, h.outcome
ORDER BY count DESC, h.command

-- name: blocking_commands
SELECT g.command, COUNT(*) AS count
FROM {guardrails} g
JOIN sessions s ON s.session_id = g.session_id
WHERE g.kind = 'hook_block'
  AND (? IS NULL OR g.hook_name = ? OR g.hook_name LIKE ? ESCAPE '\') AND {where}
GROUP BY g.command
ORDER BY count DESC, g.command
