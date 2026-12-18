# automated-sessions Specification

## Purpose

Defines which sessions are flagged as automated (scratch directories, SDK runs, near-empty sessions, excluded projects), and how reporting commands leave them out unless `--include-automated` is given.

## Requirements

### Requirement: Scratch, SDK and near-empty sessions are flagged automated
On each parse the system SHALL flag a session as automated when its working directory is `/tmp` or `/private/tmp` or a path under one of them (so `/tmpfoo` does not match), when its entrypoint is `sdk-cli`, or when it has at most one real user turn and touched no files. Field meanings are defined in `docs/DOMAIN.md` (Session, `is_automated`).

#### Scenario: Scratch directory
- **WHEN** a session's working directory is under `/tmp`
- **THEN** it SHALL be flagged automated
- Source: `tests/test_automated_sessions.py::test_tmp_cwd_is_flagged_automated`

#### Scenario: SDK entrypoint
- **WHEN** a session's entrypoint is `sdk-cli`
- **THEN** it SHALL be flagged automated
- Source: `tests/test_automated_sessions.py::test_sdk_entrypoint_is_flagged_automated`

#### Scenario: Near-empty session
- **WHEN** a session has one real user turn and touched no files
- **THEN** it SHALL be flagged automated
- Source: `tests/test_automated_sessions.py::test_trivial_session_with_no_edits_is_flagged_automated`

#### Scenario: Short session that touched a file
- **WHEN** a session has one real user turn but read a file
- **THEN** it SHALL NOT be flagged automated
- Source: `tests/test_automated_sessions.py::test_a_real_short_session_that_touched_a_file_is_not_automated`

#### Scenario: Ordinary interactive session
- **WHEN** a session has several real user turns from the CLI in a normal project folder
- **THEN** it SHALL NOT be flagged automated
- Source: `tests/test_automated_sessions.py::test_ordinary_multi_turn_session_is_not_automated`

#### Scenario: Directory that only starts with tmp
- **WHEN** a session's working directory is `/tmpfoo/project` or `/private/tmpfoo`
- **THEN** it SHALL NOT be flagged automated for that reason
- Source: `tests/test_reindex_metadata.py::test_tmp_lookalike_cwd_is_not_scratch`

#### Scenario: Scratch root itself
- **WHEN** a session's working directory is exactly `/tmp` or under `/private/tmp`
- **THEN** it SHALL be flagged automated
- Source: `tests/test_reindex_metadata.py::test_tmp_root_and_private_tmp_are_scratch`

### Requirement: Configured projects are flagged automated
The system SHALL flag a session as automated when any `exclude_projects` entry in config appears, ignoring case, in the session's project folder name or its `project_names` display name (falling back to the folder name).

#### Scenario: Excluded project
- **WHEN** `exclude_projects` contains `demo-project` and a session's project folder is `-Users-testuser-work-demo-project`
- **THEN** that session SHALL be flagged automated, even though it would not be otherwise
- Source: `tests/test_automated_sessions.py::test_excluded_project_is_flagged_automated`

### Requirement: The automated flag is stored with the session
The system SHALL store the automated flag on the session when it is indexed, and SHALL treat a session with no stored flag as not automated.

#### Scenario: Flag persisted
- **WHEN** a session under `/tmp` is indexed
- **THEN** its stored automated flag SHALL be set
- Source: `tests/test_automated_sessions.py::test_is_automated_is_persisted`

#### Scenario: Missing flag
- **WHEN** a stored session has no automated flag value
- **THEN** queries SHALL treat it as not automated
- Source: (untested): `session_index/search.py` `COALESCE(s.is_automated, 0) = 0` in `find`, `activity`, `cost`, `friction`, `first_tool_audit`, `memory_report`; `session_index/analyzer.py` `analytics`

### Requirement: Reporting commands leave automated sessions out by default
`recent`, `find`, search (`sessions "<query>"` and `sessions search`), `files <path>`, `resume`, `analytics`, `activity`, `cost`, `friction`, `audit first-tool` and `report memory` SHALL leave automated sessions out of their results unless asked to include them. For `analytics` this covers every section, the daily trend and tool trends included.

#### Scenario: recent
- **WHEN** a `/tmp` session and a normal session are indexed and the user runs `sessions recent`
- **THEN** only the normal session SHALL be listed
- Source: `tests/test_automated_sessions.py::test_recent_excludes_automated_sessions_by_default`, `tests/test_cli_characterization.py::test_recent_excludes_automated_by_default`

#### Scenario: find
- **WHEN** the same two sessions are indexed and the user runs `sessions find`
- **THEN** only the normal session SHALL be listed
- Source: `tests/test_automated_sessions.py::test_find_excludes_automated_sessions_by_default`

#### Scenario: analytics
- **WHEN** the same two sessions are indexed and the user runs `sessions analytics`
- **THEN** the overview SHALL count 1 session, and its breakdowns, daily trend and tool trends SHALL also leave the automated one out
- Source: `tests/test_automated_sessions.py::test_analytics_overview_excludes_automated_sessions_by_default`, `tests/test_analytics_breakdown.py::test_breakdowns_include_automated_sessions_only_on_request`, `tests/test_session_accounting.py::test_trends_leave_out_automated_sessions_by_default`

#### Scenario: activity
- **WHEN** the same two sessions are indexed and the user runs `sessions activity`
- **THEN** only the normal session's time SHALL be counted
- Source: `tests/test_activity_query.py::test_activity_excludes_automated_sessions_by_default`

#### Scenario: cost
- **WHEN** a `/tmp` session and a normal session used the same model
- **THEN** `sessions cost` SHALL count 1 session for that model
- Source: `tests/test_cost_query.py::test_cost_excludes_automated_sessions_by_default`

#### Scenario: friction
- **WHEN** one of four sessions in a project is flagged automated
- **THEN** `sessions friction` SHALL count 3 sessions for that project
- Source: `tests/test_friction_signals.py::test_friction_excludes_automated_sessions_by_default`

#### Scenario: audit first-tool
- **WHEN** an automated session would otherwise qualify for `sessions audit first-tool`
- **THEN** it SHALL NOT be listed
- Source: (untested): `session_index/search.py` `SessionSearch.first_tool_audit`

#### Scenario: report memory
- **WHEN** a `/tmp` session and a normal session both called basic-memory
- **THEN** `sessions report memory` SHALL report only the normal session
- Source: `tests/test_memory_report.py::test_automated_sessions_excluded_by_default`

#### Scenario: search
- **WHEN** a `/tmp` session and a normal session both mention a word and the user searches for it
- **THEN** only the normal session SHALL be listed
- Source: `tests/test_session_accounting.py::test_search_hides_automated_sessions_by_default`, `tests/test_session_accounting.py::test_cli_search_include_automated`

#### Scenario: files
- **WHEN** a `/tmp` session and a normal session both read a file and the user runs `sessions files <path>`
- **THEN** only the normal session's line SHALL be listed
- Source: `tests/test_session_accounting.py::test_files_hides_automated_sessions_by_default`, `tests/test_session_accounting.py::test_cli_files_include_automated`

#### Scenario: resume
- **WHEN** the only session for a project is flagged automated
- **THEN** `sessions resume --project <name>` SHALL print `No matching sessions.`
- Source: `tests/test_session_accounting.py::test_resume_hides_automated_sessions_by_default`

### Requirement: --include-automated brings them back
Each of `recent`, `find`, search, `files`, `resume`, `analytics`, `activity`, `cost`, `friction`, `audit first-tool` and `report memory` SHALL accept `--include-automated`, which SHALL include automated sessions alongside the rest.

#### Scenario: recent from the CLI
- **WHEN** the user runs `sessions recent 10 --include-automated`
- **THEN** every indexed fixture session SHALL be listed, automated ones included
- Source: `tests/test_cli_characterization.py::test_recent_include_automated`, `tests/test_automated_sessions.py::test_recent_include_automated_shows_everything`

#### Scenario: Aggregates
- **WHEN** `--include-automated` is passed to `analytics`, `activity`, `cost`, `friction` or `report memory`
- **THEN** the automated sessions SHALL be counted too, in the analytics trends as well
- Source: `tests/test_automated_sessions.py::test_analytics_overview_excludes_automated_sessions_by_default`, `tests/test_activity_query.py::test_activity_include_automated_shows_everything`, `tests/test_cost_query.py::test_cost_excludes_automated_sessions_by_default`, `tests/test_friction_signals.py::test_friction_excludes_automated_sessions_by_default`, `tests/test_memory_report.py::test_automated_sessions_excluded_by_default`, `tests/test_session_accounting.py::test_trends_include_automated_sessions_on_request`

#### Scenario: find and audit first-tool
- **WHEN** `--include-automated` is passed to `find` or `audit first-tool`
- **THEN** automated sessions SHALL be eligible to appear
- Source: (untested): `session_index/cli.py` `_cmd_find`, `_cmd_audit_first_tool`

#### Scenario: search, files and resume
- **WHEN** `--include-automated` is passed to search (including bare-text search), `files <path>` or `resume`
- **THEN** automated sessions SHALL be listed alongside the rest
- Source: `tests/test_session_accounting.py::test_search_include_automated_brings_them_back`, `tests/test_session_accounting.py::test_bare_text_search_accepts_include_automated`, `tests/test_session_accounting.py::test_files_include_automated_brings_them_back`, `tests/test_session_accounting.py::test_resume_include_automated_brings_them_back`

### Requirement: Lookup commands don't filter on the flag
`tools`, `skills`, `files --session`, `topics`, `context` and `stats` SHALL include automated sessions, with no option to leave them out. Each names one session or reports index-wide totals.

#### Scenario: files --session on an automated session
- **WHEN** the user runs `sessions files --session <id>` for an automated session that read a file
- **THEN** that file SHALL be listed
- Source: `tests/test_session_accounting.py::test_files_session_lists_an_automated_session_by_id`
