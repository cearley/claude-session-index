-- Fixed queries of session search and listing (session_index/search.py), loaded
-- as session_index.sql.SearchSQL.

-- name: env_dirs
SELECT DISTINCT source_env FROM sessions WHERE source_env IS NOT NULL

-- name: session_ids_with_prefix
-- Prefix lookup; the caller escapes % and _ in the prefix.
SELECT session_id FROM sessions WHERE session_id LIKE ? ESCAPE '\' ORDER BY session_id

-- name: search_result_session
SELECT session_id, project_name, title, title_display,
       client, tags, exchange_count, start_time,
       duration_minutes, has_compaction, source_env
FROM sessions WHERE session_id = ?

-- name: session_header
SELECT title_display, start_time, project_name FROM sessions WHERE session_id=?

-- name: topic_timeline
SELECT topic, captured_at, exchange_number, source
FROM session_topics
WHERE session_id = ?
ORDER BY captured_at

-- name: sessions_using_tool
SELECT s.session_id, s.title, s.title_display, s.start_time,
       st.tool_name, st.use_count
FROM session_tools st
JOIN sessions s ON s.session_id = st.session_id
WHERE st.tool_name LIKE ?
ORDER BY st.use_count DESC
LIMIT ?

-- name: top_tools
SELECT tool_name, SUM(use_count) as total,
       COUNT(DISTINCT session_id) as session_count
FROM session_tools
GROUP BY tool_name
ORDER BY total DESC
LIMIT ?

-- name: sessions_using_skill
SELECT s.session_id, s.title, s.title_display, s.start_time,
       sk.skill_name, sk.source, sk.use_count
FROM session_skills sk
JOIN sessions s ON s.session_id = sk.session_id
WHERE sk.skill_name LIKE ?
ORDER BY sk.use_count DESC
LIMIT ?

-- name: top_skills
SELECT skill_name, source, SUM(use_count) as total,
       COUNT(DISTINCT session_id) as session_count
FROM session_skills
GROUP BY skill_name, source
ORDER BY total DESC
LIMIT ?

-- name: files_in_session
SELECT session_id, path, rel_path, op, count, first_ts, last_ts
FROM session_files
WHERE session_id = ?
ORDER BY last_ts DESC

-- name: sessions_touching_path
-- Either path form matches; the caller escapes % and _. The ? before OR is include_automated.
SELECT s.session_id, s.title, s.title_display, s.start_time,
       sf.path, sf.rel_path, sf.op, sf.count, sf.last_ts
FROM session_files sf
JOIN sessions s ON s.session_id = sf.session_id
WHERE (sf.path LIKE ? ESCAPE '\' OR sf.rel_path LIKE ? ESCAPE '\')
  AND (? OR COALESCE(s.is_automated, 0) = 0)
ORDER BY s.start_time DESC
LIMIT ?

-- name: latest_compaction_summary
SELECT topic FROM session_topics
WHERE session_id = ? AND source = 'compaction_summary'
ORDER BY captured_at DESC, id DESC
LIMIT 1

-- name: topics_compact
SELECT topic, source
FROM session_topics
WHERE session_id = ?
ORDER BY captured_at
LIMIT 10
