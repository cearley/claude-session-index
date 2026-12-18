-- Queries of the Python migration steps (session_index/schema.py), loaded as
-- session_index.sql.MigrationSQL.

-- name: delete_orphan_projects
-- Projects no session points at (also used by the indexer's prune).
DELETE FROM projects WHERE project_id NOT IN (SELECT project_id FROM sessions WHERE project_id IS NOT NULL)

-- name: short_project_id_rows
-- Step 14: sessions still on a pre-full-path short project_id.
SELECT session_id, cwd, project, project_id FROM sessions
WHERE project_id IS NOT NULL AND project_id NOT LIKE '/%' AND cwd IS NOT NULL

-- name: set_session_project_id
UPDATE sessions SET project_id=? WHERE session_id=?

-- name: upsert_project_name
INSERT INTO projects (project_id, name, first_seen, last_seen) VALUES (?, ?, ?, ?)
ON CONFLICT(project_id) DO UPDATE SET name=excluded.name

-- name: refresh_project_first_seen
UPDATE projects SET first_seen =
    (SELECT MIN(start_time) FROM sessions WHERE sessions.project_id = projects.project_id)
WHERE project_id = ?
