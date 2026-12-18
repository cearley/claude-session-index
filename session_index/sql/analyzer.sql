-- Fixed queries of session_index/analyzer.py, loaded as
-- session_index.sql.AnalyzerSQL.

-- name: context_session
SELECT session_id, file_path, title_display, project_name, client, start_time, exchange_count, duration_minutes FROM sessions WHERE session_id = ?
