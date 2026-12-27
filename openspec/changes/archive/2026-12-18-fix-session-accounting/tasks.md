## 1. Spec
- [x] 1.1 Deltas; `openspec validate fix-session-accounting --strict`
## 2. Tests first
- [x] 2.1 Search, files and resume hide automated sessions by default; --include-automated brings them back
- [x] 2.2 analytics active-time sums (NULL as 0) and the active-first output format
- [x] 2.3 Trend sections honor client/project/env/automated filters; tool trends on last activity
- [x] 2.4 cost, friction, activity and analytics group projects by identity
- [x] 2.5 --env substring and --env current on recent, find, analytics; _env_label
- [x] 2.6 Full-path project_id, old short-key overrides, re-parse and pruning, `--project .`, two `api` repos stay apart
- [x] 2.8 Frozen-row migration (deleted transcript), gone-cwd hint (short and full-path), idempotence, natural-case path keys, NULL-safe `--exclude-project`, root cwd, `--project .` from a real repo's subfolder
- [x] 2.7 `--project` matches the project name; label never an arbitrary folder; activity `projects` column; daily trend for a session started before the window
## 3. Implement
- [x] 3.1 search.py: include_automated on search and files_usage; PROJECT_KEY/PROJECT_LABEL grouping in activity, cost, friction
- [x] 3.2 analyzer.py: filter/period split (`_analytics_filters`), `_trends`, active-time sums and format
- [x] 3.3 cli.py: --include-automated on search, files, resume
- [x] 3.4 indexer.py/parsing.py: full-path project_id, short-key override lookup, `_prune_projects`, PARSER_VERSION 15
- [x] 3.6 indexer.py: `known_id` hint, `_migrate_short_project_ids` in `connect()`; search.py: label fallback to the id's last segment, NULL-safe PROJECT_MATCH
- [x] 3.5 README, SKILL.md, DOMAIN.md
## 4. Wrap-up
- [x] 4.1 `uv run pytest` green; `just lint` on touched files (no new findings)
