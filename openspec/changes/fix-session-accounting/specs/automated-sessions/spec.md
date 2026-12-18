## ADDED Requirements

### Requirement: Lookup commands don't filter on the flag
`tools`, `skills`, `files --session`, `topics`, `context` and `stats` SHALL include automated sessions, with no option to leave them out. Each names one session or reports index-wide totals.

#### Scenario: files --session on an automated session
- **WHEN** the user runs `sessions files --session <id>` for an automated session that read a file
- **THEN** that file SHALL be listed
- Source: `tests/test_session_accounting.py::test_files_session_lists_an_automated_session_by_id`

## MODIFIED Requirements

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

## REMOVED Requirements

### Requirement: Other commands don't filter on the flag
**Reason**: Search and `files <path>` now hide automated sessions by default, and `resume` accepts `--include-automated`, so one rule covers every listing.
**Migration**: Pass `--include-automated` to search, `files` or `resume` to see automated sessions. The commands that still don't filter are in "Lookup commands don't filter on the flag".
