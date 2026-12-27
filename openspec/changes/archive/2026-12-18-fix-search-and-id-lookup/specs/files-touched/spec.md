## MODIFIED Requirements

### Requirement: sessions files finds sessions by path
The system SHALL, for `sessions files <path>`, list every (session, path, operation) whose path contains the given substring, newest session first, up to `-n` (default 20) lines, each showing the session ID prefix, session date, operation, count, full path and session title, under a header with the number of matches. The substring SHALL match literally (`%` and `_` are not wildcards), ignoring ASCII case. Giving neither a path nor `--session` SHALL be a usage error.

#### Scenario: Path substring
- **WHEN** the user runs `sessions files setup-memory`
- **THEN** the system SHALL print `📄 2 matches for 'setup-memory'` and one line for the `Read ×1` and one for the `Edit ×2` of that SKILL.md, each followed by the session's title
- Source: `tests/test_cli_characterization.py::test_files_path_substring`, `tests/test_files_touched.py::test_files_cli_finds_a_session_by_path_substring`

#### Scenario: No match
- **WHEN** no recorded path contains the substring
- **THEN** the system SHALL print `No matching files.`
- Source: (untested) `session_index/cli.py` `_cmd_files`

#### Scenario: Wildcard characters are literal
- **WHEN** the user runs `sessions files %` or `sessions files setup_memory` and no recorded path contains that literal text
- **THEN** the system SHALL print `No matching files.`
- Source: `tests/test_search_and_id_lookup.py::test_files_substring_wildcards_are_literal`

#### Scenario: No arguments
- **WHEN** the user runs `sessions files` with neither a path nor `--session`
- **THEN** the system SHALL print `Give a path substring or --session <ID>.` to stderr and exit with status 2
- Source: `tests/test_search_and_id_lookup.py::test_files_without_arguments_is_a_usage_error`

### Requirement: sessions files --session lists one session's files
The system SHALL, for `sessions files --session <ID>`, where `<ID>` is a full session ID or a prefix (resolved as in session-search, "Session IDs can be given as a prefix"), list everything that session touched, one line per path and operation with its count, most recently touched first.

#### Scenario: One session's files
- **WHEN** the user runs `sessions files --session files-touched-session`
- **THEN** the system SHALL print `📄 Files touched in files-to` followed by its `Write`, `NotebookEdit`, `Edit ×2` and `Read` lines, most recent first
- Source: `tests/test_cli_characterization.py::test_files_by_session`, `tests/test_files_touched.py::test_files_cli_for_one_session_lists_everything_touched`

#### Scenario: Prefix
- **WHEN** the user runs `sessions files --session files-to`
- **THEN** the system SHALL print the same output as for the full ID
- Source: `tests/test_search_and_id_lookup.py::test_files_session_accepts_a_prefix`

### Requirement: find --file filters sessions by touched path
The system SHALL, for `sessions find --file <path>`, return the sessions that touched any path containing the substring, matched as in `sessions files` (literal, ignoring ASCII case), as session result cards. Like other `find` filters, it excludes automated sessions by default (see automated-sessions).

#### Scenario: Filter by path
- **WHEN** the user runs `sessions find --file setup-memory-workflow`
- **THEN** the system SHALL return the one session that touched that skill's files
- Source: `tests/test_files_touched.py::test_find_dash_dash_file_filters_sessions_by_touched_path`

#### Scenario: Wildcard characters are literal
- **WHEN** the user runs `sessions find --file setup_memory`
- **THEN** the system SHALL return no sessions, because no path contains that literal text
- Source: `tests/test_search_and_id_lookup.py::test_find_file_wildcards_are_literal`
