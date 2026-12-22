-- session_index/skill_inventory.py's queries (A4 D8). {owner} is session_events or, with --agents, its rows with a child
-- key's counted as its session's (search_filters.OWNER_FILLS).

-- name: used
SELECT e.name, CASE e.kind WHEN 'skill' THEN 'tool' ELSE 'slash' END AS source, COUNT(*) AS total,
       COUNT(DISTINCT e.session_id) AS session_count, MAX(e.ts) AS last_ts
FROM {owner} e
JOIN sessions s ON s.session_id = e.session_id
WHERE e.kind IN ('skill', 'slash') AND e.name IS NOT NULL AND {where}
GROUP BY e.name, e.kind
ORDER BY last_ts DESC, e.name

-- name: used_in
-- Where each name was used: the project folders its definition may be in.
SELECT DISTINCT e.name, s.cwd
FROM {owner} e
JOIN sessions s ON s.session_id = e.session_id
WHERE e.kind IN ('skill', 'slash') AND e.name IS NOT NULL AND s.cwd IS NOT NULL AND {where}
