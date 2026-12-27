-- Queries of session_index/analyzer.py, loaded as session_index.sql.AnalyzerSQL.
--
-- The analytics queries carry {slots}: session_index.sql.Template fills them
-- only from the whitelist fragments in search.py and analyzer.py, and values
-- stay ? parameters. {where} is analytics()'s filters (search_filters.Filters).

-- name: context_session
SELECT session_id, file_path, title_display, project_name, client, start_time, exchange_count, duration_minutes FROM sessions WHERE session_id = ?

-- name: time_per_client
SELECT s.client, COUNT(*) as sessions,
       SUM(COALESCE(s.active_minutes, 0)) as active_minutes,
       SUM(s.duration_minutes) as total_minutes,
       ROUND(AVG(s.exchange_count), 1) as avg_exchanges
FROM sessions s
WHERE {where} AND s.client IS NOT NULL
GROUP BY s.client ORDER BY active_minutes DESC, total_minutes DESC

-- name: overview
SELECT COUNT(*) as total_sessions,
       SUM(COALESCE(active_minutes, 0)) as total_active_minutes,
       ROUND(AVG(COALESCE(active_minutes, 0)), 1) as avg_active_minutes,
       SUM(duration_minutes) as total_minutes,
       ROUND(AVG(duration_minutes), 1) as avg_duration,
       ROUND(AVG(exchange_count), 1) as avg_exchanges,
       SUM(CASE WHEN has_compaction = 1 THEN 1 ELSE 0 END) as compacted_sessions
FROM sessions s
WHERE {where}

-- name: top_tools
SELECT st.tool_name, SUM(st.use_count) as total,
       COUNT(DISTINCT st.session_id) as session_count
FROM session_tools st
JOIN sessions s ON s.session_id = st.session_id
WHERE {where}
GROUP BY st.tool_name ORDER BY total DESC LIMIT 15

-- name: top_topics
SELECT st.topic, COUNT(*) as mentions, st.source
FROM session_topics st
JOIN sessions s ON s.session_id = st.session_id
WHERE {where}
GROUP BY st.topic
ORDER BY mentions DESC
LIMIT 20

-- name: by_project
-- Sessions per project, by project identity (labelled with its name).
SELECT {project_label} as project_name, COUNT(*) as sessions,
       SUM(COALESCE(s.active_minutes, 0)) as active_minutes,
       SUM(s.duration_minutes) as total_minutes
FROM sessions s
{project_join}
WHERE {where}
GROUP BY {project_key} ORDER BY sessions DESC

-- name: daily_trend
-- {where} includes the trend's own window (last activity in the last 14 days).
SELECT date(s.start_time) as day, COUNT(*) as sessions,
       SUM(COALESCE(s.active_minutes, 0)) as active_minutes,
       SUM(s.duration_minutes) as minutes
FROM sessions s
WHERE {where}
GROUP BY day ORDER BY day

-- name: tool_trends
-- This week vs last week by last activity. The two ? are this week's start;
-- {where} includes the 14-day window.
SELECT st.tool_name,
       SUM(CASE WHEN {last_active} >= ? THEN st.use_count ELSE 0 END) as this_week,
       SUM(CASE WHEN {last_active} < ? THEN st.use_count ELSE 0 END) as last_week
FROM session_tools st
JOIN sessions s ON s.session_id = st.session_id
WHERE {where}
GROUP BY st.tool_name
HAVING this_week > 0 OR last_week > 0
ORDER BY this_week DESC
LIMIT 15

-- name: by_env
SELECT s.source_env AS env, COUNT(*) AS sessions,
       SUM(COALESCE(s.active_minutes, 0)) AS active_minutes, SUM(s.duration_minutes) AS total_minutes
FROM sessions s
WHERE {where}
GROUP BY s.source_env ORDER BY sessions DESC

-- name: by_model
SELECT sm.model AS model, COUNT(DISTINCT sm.session_id) AS sessions, SUM(sm.messages) AS messages,
       SUM(sm.input_tokens + sm.output_tokens + sm.cache_creation_input_tokens
           + sm.cache_read_input_tokens) AS total_tokens
FROM session_models sm JOIN sessions s ON s.session_id = sm.session_id
WHERE {where}
GROUP BY sm.model ORDER BY total_tokens DESC

-- name: by_skill
SELECT sk.skill_name, SUM(sk.use_count) AS uses, COUNT(DISTINCT sk.session_id) AS sessions
FROM session_skills sk JOIN sessions s ON s.session_id = sk.session_id
WHERE {where}
GROUP BY sk.skill_name ORDER BY sessions DESC, uses DESC LIMIT 15

-- name: by_mcp_server
-- MCP tools only (mcp__<server>__<fn>); {mcp_server} extracts <server>.
SELECT {mcp_server} AS server, SUM(st.use_count) AS calls,
       COUNT(DISTINCT st.tool_name) AS tools, COUNT(DISTINCT st.session_id) AS sessions
FROM session_tools st JOIN sessions s ON s.session_id = st.session_id
WHERE {where} AND st.tool_name LIKE 'mcp\_\_%\_\_%' ESCAPE '\'
GROUP BY server ORDER BY calls DESC LIMIT 15
