## MODIFIED Requirements

### Requirement: --project . means the current folder
The system SHALL, when `--project .` is given, resolve the current working directory to its project (the git root when inside a repository) and show only sessions from that exact project, instead of matching `.` as a substring.

#### Scenario: Resume from inside a project
- **WHEN** the user runs `sessions resume --project .` from a folder inside a project
- **THEN** the system SHALL show only sessions belonging to that folder's project
- Source: `tests/test_resume_and_topic_capture.py::test_resume_dot_project_from_the_cli`

### Requirement: --branch filters by git branch
The system SHALL keep only sessions whose recorded git branch contains the `--branch` value as a substring.

#### Scenario: Branch substring
- **WHEN** one session is on `feature/oauth-refactor`, another on `main`, and the user filters with `--branch oauth`
- **THEN** only the `feature/oauth-refactor` session SHALL be returned
- Source: `tests/test_resume.py::test_find_filters_by_branch`

#### Scenario: Branch filter from the CLI
- **WHEN** the user runs `sessions resume --project demo --branch nomatch` and no session's branch contains `nomatch`
- **THEN** the system SHALL print `No matching sessions.`, and with `--branch main` it SHALL show the sessions on `main`
- Source: `tests/test_resume_and_topic_capture.py::test_resume_branch_from_the_cli`

### Requirement: Resume card prints a ready-to-run resume command
The system SHALL end each card with `→ [cd <cwd> && ][CLAUDE_CONFIG_DIR=<env dir> ]claude --resume <session_id>`, with `<cwd>` and `<env dir>` shell-quoted so the line pastes into a POSIX shell as is. The env dir is the source environment without its trailing `/projects`, and is left out when it is named `.claude` (the default, judged by name, not this machine's home). The `cd` part is left out when no working directory was recorded.

#### Scenario: Default environment
- **WHEN** the session came from `/Users/testuser/.claude/projects`
- **THEN** the command SHALL be `cd /Users/testuser/work/demo-project && claude --resume abc123`
- Source: `tests/test_resume.py::test_resume_command_omits_claude_config_dir_for_the_default_environment`

#### Scenario: Named environment
- **WHEN** the session came from `/Users/testuser/.claude-work/projects`
- **THEN** the command SHALL be `cd /Users/testuser/work/demo-project && CLAUDE_CONFIG_DIR=/Users/testuser/.claude-work claude --resume abc123`
- Source: `tests/test_resume.py::test_resume_command_includes_claude_config_dir_for_a_named_environment`, `tests/test_cli_characterization.py::test_resume_by_project`

#### Scenario: Paths that need quoting
- **WHEN** the working directory is `/Users/test user/it's here` and the environment is `/Users/test user/.claude-work/projects`
- **THEN** the command SHALL be `cd '/Users/test user/it'"'"'s here' && CLAUDE_CONFIG_DIR='/Users/test user/.claude-work' claude --resume abc123`
- Source: `tests/test_resume_and_topic_capture.py::test_resume_command_quotes_paths`

#### Scenario: Unknown working directory
- **WHEN** the session has no recorded working directory
- **THEN** the command SHALL start with `claude --resume` (after any `CLAUDE_CONFIG_DIR=` prefix), with no `cd` part
- Source: `tests/test_resume_and_topic_capture.py::test_resume_command_without_cwd_has_no_cd`
