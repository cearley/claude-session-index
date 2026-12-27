## Why

Group D2 of the v1.0.0 spec gaps (`openspec/changes/archive/2026-12-18-baseline-v1-specs/proposal.md`, "Gaps noted while writing"). Sessions are counted differently from one command to the next:

- Automated sessions (scratch dirs, SDK runs, near-empty) are hidden by `recent`, `find` and the reports, but text search and `files` always show them, and `resume` always hides them with no way to opt in.
- `analytics` reports wall-clock hours (start to end, idle time included), while `activity` reports active time, so the two disagree for the same sessions.
- The analytics daily trend and tool trends ignore every filter (`--client`, `--project`, `--env`, automated), and the tool trends bucket on start time.
- `cost`, `friction`, `activity` and `analytics` group projects by the legacy per-folder `project_name`, so two folders that resolve to one project (`project_id`) show as two rows.
- `--env` and `_env_label` have no tests.
- `project_id` is only the lowercased last segment of the git root (or cwd), so `/x/clientA/api` and `/x/clientB/api` are one project. Grouping by it would merge unrelated projects, `activity --by project` timesheets included.

## What Changes

Decided with the user on 2026-12-18:

- **One automated-session rule.** Search (`sessions "<query>"`, `sessions search`), `files <path>` and `resume` hide automated sessions by default and accept `--include-automated`, like every other listing or report. `files --session <id>` names one session explicitly and still lists its files whatever its flag. `SessionSearch.search` and `SessionSearch.files_usage` gain `include_automated=False`.
- **analytics shows active time first, wall-clock alongside.** The overview, time per client, by project, by environment and daily trend sum `active_minutes` (NULL counted as 0) next to the wall-clock `duration_minutes`. Output reads `📊 3 sessions · 0.1h active (1.6h wall-clock) · avg 1.7min active/session · avg 1.3 exchanges`; per-row lines read `0.1h active (1.6h wall-clock)`. New dict keys: `overview.total_active_minutes`, `overview.avg_active_minutes`, and `active_minutes` on `time_per_client`, `by_project`, `by_env` and `daily_trend` rows. Existing keys are kept. Time per client is ordered by active minutes.
- **Trend sections honor filters.** The daily trend and tool trends take every analytics filter except the period flag; they keep their own 14-day and this-week-vs-last-week windows, now tested against last activity (`end_time`, else `start_time`) with UTC cutoffs. The daily trend still buckets by start date.
- **Stronger project identity.** `project_id` becomes the lowercased full path of the git root, or of the cwd when there's no repository or the cwd is gone; the display name is still the last segment. `project_names` overrides still accept the raw folder name and the old short key (the lowercased display name), as well as the new full-path id. Existing rows move to the new ids two ways. (1) A one-time migration runs whenever `SessionIndexer.connect()` opens the DB for writing: it recomputes the id from the stored `sessions.cwd` for every row still on a short id, including frozen rows whose transcript is gone, upserts the projects rows (`first_seen` = earliest session start) and prunes. A `SELECT 1 ... LIMIT 1` check makes it a no-op afterwards. (2) `PARSER_VERSION` goes to 15, so transcripts that still exist are re-parsed too. When a cwd no longer exists, the stored id is the hint: a full-path id is kept if the cwd is under it, and a short id picks the ancestor whose display name it is (`app` + `/w/app/frontend` gives `/w/app`). After every backfill or incremental pass, and after the migration, `projects` rows no session references are deleted.
- `project_names` keys that look like paths are lowercased, so an override can use the path's natural case.
- **Projects grouped by identity.** `analytics`' by-project section, `activity --by project`, `cost --by project` and `friction --by project` group by `COALESCE(project_id, project_name)` and label each bucket with `projects.name`, else the id's last path segment (not the full path, which would put home directories into exports), else `project_name`. Output keys (`project_name` in analytics, `project` elsewhere) are unchanged. `activity`'s `projects` column (used by `--format freshbooks`) carries the label too.
- **`--project <text>` also matches the project's name** on `find` (and `--exclude-project`), `resume`, `activity`, `analytics` and `audit first-tool`, so a label copied from a report works as input.
- Tests for `--env <substring>` and `--env current` on `recent`, `find` and `analytics`, and for `_env_label`.

**Behavior change:** this is a fix, not marked breaking. Its effects:
- Searches, `files <path>` and the analytics trends can return fewer rows, because automated sessions are gone unless `--include-automated` is given.
- analytics hours drop to active time; wall-clock is still shown in parentheses.
- Project values in `activity`/`cost`/`friction` tables, CSV, JSON and freshbooks output, and in analytics' by-project section, change from folder strings to project names (for example `demo project` instead of `-Users-testuser-work-demo-project`), and rows are ordered by that label.
- Project ids change. Rows move to them through the migration the first time the index is opened for writing (`sessions index`, the LaunchAgent, a SessionEnd hook), and live transcripts are also re-parsed on the next index (`PARSER_VERSION` 15). Folders that differ only in case merge; same-named repos under different parents (`/x/clientA/api`, `/x/clientB/api`) split into two rows with the same label. A `project_names` override keyed by the full-path id tells them apart.
- `projects.name` is last-write-wins on re-index. Orphaned `projects` rows are now deleted, where before they were kept forever.
- Saved config keyed by the old short id keeps working.

## Capabilities

### Modified Capabilities

- `automated-sessions`:
  - MODIFIED: Reporting commands leave automated sessions out by default; --include-automated brings them back.
  - REMOVED "Other commands don't filter on the flag", replaced by the ADDED "Lookup commands don't filter on the flag".
- `activity-reporting`:
  - MODIFIED: sessions analytics overview; sessions analytics breakdowns.
  - REMOVED "sessions analytics filters", replaced by the ADDED "sessions analytics filters apply to every section".
  - ADDED: sessions analytics reports active and wall-clock time; Analytics and activity group projects by identity.
- `usage-signals`:
  - ADDED: Cost and friction group projects by identity.
- `session-metadata`:
  - MODIFIED: Project identity from the working directory.
  - ADDED: --project text also matches the project's name.
- `session-resume`:
  - MODIFIED: sessions resume picks the most recent matching sessions; --project . means the current folder.
- `multi-projects-dir`:
  - MODIFIED: --env flag filters to a specific environment; Session display includes environment label (sources only).

## Out of scope

- `--env` is a substring match on the source path, so `--env current` with `CLAUDE_CONFIG_DIR=~/.claude` also matches `~/.claude-work` and the other sibling environments. A test records the current behavior (`tests/test_session_accounting.py::test_env_current_for_the_default_dir_also_matches_sibling_envs`). Fixing it is left for a later change.
- `sessions stats` still counts sessions per legacy `project_name`.
- Known trade-offs, left as they are: same-named projects under different parents can't be told apart by label without a `project_names` override; lowercasing merges paths that differ only in case, which are distinct directories on Linux; symlinks aren't resolved, so one repo reached through two paths is two projects.
- Read-only commands (`recent`, `find`, reports) don't run the migration. They only open SessionIndexer for the first-run backfill, so until the next write, an old DB still shows short ids.
- The daily trend buckets by start date, so a session started before the 14-day window but active in it appears under its start date.

## Impact

- Code: `session_index/search.py` (`PROJECT_KEY`, `PROJECT_LABEL`, `PROJECT_JOIN`, `PROJECT_MATCH`, `search`, `files_usage`, `find`, `activity`, `cost`, `friction`, `first_tool_audit`), `analyzer.py` (`analytics`, `_analytics_filters`, `_trends`, `format_analytics`), `cli.py` (`--include-automated` on `search`, `files`, `resume`), `indexer.py` (`resolve_project_identity` and its `_git_root`/`_hinted_root`/`_display_name` helpers, `_resolve_project_display`, `_stored_project_id`, `_migrate_short_project_ids`, `_prune_projects`, `_project_name_map`), `parsing.py` (`PARSER_VERSION` 15).
- Docs: `README.md`, `skills/session-index/SKILL.md`, `docs/DOMAIN.md`.
- Tests: new `tests/test_session_accounting.py`. Updated: `tests/test_project_identity.py` and `tests/test_project_entity.py` (full-path ids; the different-parents merge test now asserts two projects), `tests/test_friction_signals.py` (`PARSER_VERSION >= 14`), `tests/test_cli_characterization.py` (analytics output), `tests/test_friction_signals.py` and `tests/test_activity_query.py` (project label), `tests/test_assistant_text_search.py` (its fixture is near-empty, so it now passes `include_automated=True`).
