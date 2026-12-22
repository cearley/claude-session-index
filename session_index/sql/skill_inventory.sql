-- session_index/skill_inventory.py's queries (A4 D8). {skills} and {events} are session_skills and session_events or, with
-- --agents, their rows with a child key's counted as its session's (search_filters.OWNER_FILLS). Uses come from
-- session_skills, which also has the sessions last parsed before the event log existed.

-- name: used
-- last_ts is the last use the event log has, else the session's last activity.
WITH last_use AS (
    SELECT e.session_id, e.name, MAX(e.ts) AS ts
    FROM {events} e
    WHERE e.kind IN ('skill', 'slash')
    GROUP BY e.session_id, e.name
)
SELECT k.skill_name AS name, k.source, SUM(k.use_count) AS total, COUNT(DISTINCT k.session_id) AS session_count,
       MAX(COALESCE(u.ts, s.end_time, s.start_time)) AS last_ts
FROM {skills} k
JOIN sessions s ON s.session_id = k.session_id
LEFT JOIN last_use u ON u.session_id = k.session_id AND u.name = k.skill_name
WHERE {where}
GROUP BY k.skill_name, k.source
ORDER BY last_ts DESC, k.skill_name

-- name: used_in
-- The project folders a name's definition may be in: each session's cwd or, for a session with none recorded, those of
-- the other sessions in its transcript folder.
SELECT DISTINCT k.skill_name AS name, COALESCE(s.cwd, other.cwd) AS cwd
FROM {skills} k
JOIN sessions s ON s.session_id = k.session_id
LEFT JOIN sessions other ON s.cwd IS NULL AND other.project = s.project AND other.cwd IS NOT NULL
WHERE COALESCE(s.cwd, other.cwd) IS NOT NULL AND {where}
