## MODIFIED Requirements

### Requirement: sessions resume picks the most recent matching sessions
The system SHALL, for `sessions resume`, show the `-n` (default 3) most recently started sessions whose project name, folder or project record name contains `--project` and whose git branch contains `--branch`, newest first, and SHALL print `No matching sessions.` when none match. It excludes automated sessions unless `--include-automated` is given (see automated-sessions).

#### Scenario: By project
- **WHEN** the user runs `sessions resume --project demo` and three non-automated sessions belong to that project
- **THEN** the system SHALL print a card for each of them
- Source: `tests/test_cli_characterization.py::test_resume_by_project`

#### Scenario: No match
- **WHEN** the user runs `sessions resume --project zzznotaproject`
- **THEN** the system SHALL print exactly `No matching sessions.`
- Source: `tests/test_cli_characterization.py::test_resume_no_matches`

#### Scenario: Limit
- **WHEN** the user runs `sessions resume --project demo -n 1`
- **THEN** the system SHALL print only the most recently started matching session
- Source: (untested) `session_index/cli.py` `_cmd_resume`

#### Scenario: Automated session on request
- **WHEN** the only session for a project is flagged automated and the user runs `sessions resume --project <name> --include-automated`
- **THEN** the system SHALL print its card
- Source: `tests/test_session_accounting.py::test_resume_include_automated_brings_them_back`

### Requirement: --project . means the current folder
The system SHALL, when `--project .` is given, resolve the current working directory to its project (the git root when inside a repository) and show only sessions from that exact project, instead of matching `.` as a substring.

#### Scenario: Resume from inside a project
- **WHEN** the user runs `sessions resume --project .` from a folder inside a project
- **THEN** the system SHALL show only sessions belonging to that folder's project
- Source: `tests/test_resume_and_topic_capture.py::test_resume_dot_project_from_the_cli`, `tests/test_session_accounting.py::test_dot_project_from_a_subfolder_of_a_real_repo`

#### Scenario: Same folder name elsewhere
- **WHEN** the user runs `sessions resume --project .` from a folder with the same name as an indexed project but a different parent
- **THEN** the system SHALL print `No matching sessions.`
- Source: `tests/test_session_accounting.py::test_dot_project_resolves_to_the_same_full_path_id`
