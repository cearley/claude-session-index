# session-resume Specification

## Purpose

Defines `sessions resume`, which answers "where did we leave off?" for a project or branch by showing the latest sessions' last exchanges, files touched and a ready-to-run resume command.

## Requirements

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

### Requirement: Resume card shows where the session left off
The system SHALL print, for each session, a card with its title, start time, environment label and active minutes, the session's last three cleaned user prompts in chronological order (each cut to 200 characters), and Claude's last non-empty reply (cut to 400 characters), read from the session's transcript, or from its archive copy when the transcript is gone. Which prompts count as "cleaned" is defined by transcript-text-cleaning.

#### Scenario: Last prompts and reply
- **WHEN** a session's transcript has the prompts "Let's refactor the auth module." and "Great, now also add rate limiting." and Claude's last reply "Added rate limiting to the login endpoint."
- **THEN** the card SHALL show both prompts in that order and that reply
- Source: `tests/test_resume.py::test_last_messages_returns_cleaned_user_prompts_in_chronological_order`, `tests/test_resume.py::test_last_messages_returns_claudes_last_reply`, `tests/test_cli_characterization.py::test_resume_by_project`

#### Scenario: Only the most recent prompts
- **WHEN** a session has more prompts than are asked for
- **THEN** only the most recent ones SHALL be shown
- Source: `tests/test_resume.py::test_last_messages_limits_to_n_most_recent_prompts`

#### Scenario: Transcript file missing
- **WHEN** the session's transcript file no longer exists and has no archive copy
- **THEN** the card SHALL show no prompts and no reply, and still show the rest
- Source: `tests/test_resume.py::test_last_messages_on_missing_file_returns_empty`

#### Scenario: Transcript file missing but archived
- **WHEN** the session's transcript file no longer exists but has an archive copy
- **THEN** the card SHALL show the same prompts and reply as it did from the transcript
- Source: `tests/test_archive_reads.py::test_resume_card_reads_the_archive_copy` (written in this change)

#### Scenario: Card header
- **WHEN** a session card is printed
- **THEN** its first lines SHALL be `╭─── <title>` and a metadata line of start time (to the minute), `env:<name>` and `<N>min active`
- Source: `tests/test_cli_characterization.py::test_resume_by_project` (title line); metadata line (untested) `session_index/resume.py` `format_resume_meta`

### Requirement: Resume card lists files touched
The system SHALL list under `Files touched:` up to eight of the session's touched files, most recently touched first, each with its operation and path, and SHALL omit the section when the session touched no files.

#### Scenario: Session that wrote files
- **WHEN** a session wrote `/Users/testuser/work/demo-project/README.md`
- **THEN** its card SHALL show `Files touched:` and a `Write` line for that path
- Source: `tests/test_cli_characterization.py::test_resume_by_project`

#### Scenario: More than eight files
- **WHEN** a session touched more than eight (path, operation) pairs
- **THEN** only the eight most recently touched SHALL be listed
- Source: (untested) `session_index/resume.py` `format_resume_files`

### Requirement: Resume card shows the last compaction summary
The system SHALL show the session's latest compaction-summary topic, when it has any, as `Last compaction summary: <text>`, where the text is that topic (the summary cut to 120 characters). With several, it SHALL show the latest: the most recently captured, and among summaries captured together (one parse), the one that comes last in the transcript.

#### Scenario: Compacted session
- **WHEN** a session was compacted
- **THEN** its card SHALL include `Last compaction summary:` followed by the summary text, cut to 120 characters
- Source: `tests/test_resume.py::test_latest_compaction_summary_is_found`, `tests/test_cli_characterization.py::test_resume_by_project`

#### Scenario: Never compacted
- **WHEN** a session was never compacted
- **THEN** no compaction summary line SHALL be shown
- Source: `tests/test_resume.py::test_latest_compaction_summary_is_none_without_compaction`

#### Scenario: Several summaries from one parse
- **WHEN** a session's transcript holds two compaction summaries and it is indexed once
- **THEN** the card SHALL show the second one
- Source: `tests/test_reindex_metadata.py::test_latest_compaction_summary_is_the_last_in_the_transcript`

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
