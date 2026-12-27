# files-touched Specification

## Purpose

Defines how sessions record the files Claude read, edited or wrote, and how `sessions files` and `find --file` answer "when did we last touch this file?"

## Requirements

### Requirement: Files touched come from file tools only
The system SHALL record a file as touched by a session when Claude calls Read, Edit, Write, MultiEdit or NotebookEdit on it, recording the tool name as the operation. Paths given to Grep or Glob SHALL NOT be recorded. Field meanings are defined in `docs/DOMAIN.md` (Files touched).

#### Scenario: Each file tool is recorded under its own operation
- **WHEN** a session reads and edits a SKILL.md, writes a README.md and edits a notebook
- **THEN** the system SHALL record SKILL.md under both `Read` and `Edit`, README.md under `Write`, and the notebook under `NotebookEdit`
- Source: `tests/test_files_touched.py::test_file_usage_is_extracted_per_op_with_counts_and_timestamps`

#### Scenario: Search roots are not files touched
- **WHEN** a session runs Grep with a directory path (Glob is excluded the same way in code, `session_index/parsing.py:146-152`, but has no fixture)
- **THEN** that directory SHALL NOT appear among the session's files touched
- Source: `tests/test_files_touched.py::test_grep_and_glob_path_arguments_are_not_recorded_as_files_touched`

### Requirement: Repeat touches are counted
The system SHALL keep one entry per session, path and operation, with how many times that operation was used on that path and the first and last time it happened. Re-indexing a session SHALL replace its entries rather than add to them.

#### Scenario: Two edits to one file
- **WHEN** a session edits the same file twice
- **THEN** the file's `Edit` entry SHALL show a count of 2 with the first and second edit times as its first and last touch
- Source: `tests/test_files_touched.py::test_file_usage_is_extracted_per_op_with_counts_and_timestamps`, `tests/test_files_touched.py::test_session_files_table_has_one_row_per_path_and_op`

#### Scenario: Re-indexing does not duplicate
- **WHEN** the same session is indexed twice
- **THEN** it SHALL still have exactly one entry per path and operation
- Source: `tests/test_files_touched.py::test_reindexing_replaces_session_files_rows_not_duplicates`

### Requirement: Paths match in absolute or project-relative form
The system SHALL also record each touched path relative to the session's working directory when the file is under it, and path lookups SHALL match a substring of either form.

#### Scenario: Relative path recorded
- **WHEN** a session in `/Users/testuser/work/demo-project` touches `/Users/testuser/work/demo-project/skills/setup-memory-workflow/SKILL.md`
- **THEN** the relative path SHALL be `skills/setup-memory-workflow/SKILL.md`
- Source: `tests/test_files_touched.py::test_rel_path_is_relative_to_the_session_cwd`

### Requirement: sessions files finds sessions by path
The system SHALL, for `sessions files <path>`, list every (session, path, operation) whose path contains the given substring, newest session first, up to `-n` (default 20) lines, each showing the session ID prefix, session date, operation, count, full path and session title, under a header with the number of matches. The substring SHALL match literally (`%` and `_` are not wildcards), ignoring ASCII case. Giving neither a path nor `--session` SHALL be a usage error.

#### Scenario: Path substring
- **WHEN** the user runs `sessions files setup-memory`
- **THEN** the system SHALL print `📄 2 matches for 'setup-memory'` and one line for the `Read ×1` and one for the `Edit ×2` of that SKILL.md, each followed by the session's title
- Source: `tests/test_cli_characterization.py::test_files_path_substring`, `tests/test_files_touched.py::test_files_cli_finds_a_session_by_path_substring`

#### Scenario: No match
- **WHEN** no recorded path contains the substring
- **THEN** the system SHALL print `No matching files.`
- Source: (untested) `session_index/cli_usage.py` `cmd_files`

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

### Requirement: Files touched by subagents with --agents
`sessions files <path>`, `sessions files --session <ID>` and `sessions find --file <path>` SHALL list only sessions' own file touches by default. With `--agents`, `sessions files` SHALL also list each child's touches (subagent-transcripts) under its session, and `find --file` SHALL also match sessions whose children touched the path.

#### Scenario: A file only a child touched
- **WHEN** only a session's child edited `src/app.py`
- **THEN** `sessions files app.py` SHALL list nothing and `sessions files app.py --agents` SHALL list the session
- Source: `tests/test_cli_agents.py::test_files_agents_flag` (written in this change)
