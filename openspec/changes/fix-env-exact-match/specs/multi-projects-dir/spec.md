## ADDED Requirements

### Requirement: --env selects environments exactly
The `--env` flag on `recent`, `find` and `analytics` SHALL keep only sessions from the environment it names. A value without `/` SHALL equal the session's `env:<name>` label name. A value with `/` SHALL name one config directory exactly: `~` expanded, a relative path taken from the current directory, a trailing `/` or `/projects` ignored. `current` SHALL mean the `CLAUDE_CONFIG_DIR` directory, resolved the same way.

#### Scenario: Name matches the label exactly
- **WHEN** sessions exist in `~/.claude`, `~/.claude-work` and `~/.claude-work2`, and the user runs `sessions recent --env work`
- **THEN** only the `env:work` sessions SHALL be listed; `--env claude` SHALL list only `~/.claude` sessions
- Source: `tests/test_env_matching.py::test_env_name_matches_the_label_exactly`, `tests/test_session_accounting.py::test_env_name_filters_session_lists`

#### Scenario: Analytics uses the same rule
- **WHEN** the user runs `sessions analytics --env work` with those three environments
- **THEN** the overview SHALL count only the `env:work` sessions, from the CLI and the Python API alike
- Source: `tests/test_env_matching.py::test_analytics_env_name_is_exact`, `tests/test_env_matching.py::test_analytics_api_env_name_is_exact`, `tests/test_session_accounting.py::test_env_name_filters_analytics`

#### Scenario: --env current matches one directory
- **WHEN** `CLAUDE_CONFIG_DIR` is `~/.claude` and the user runs `sessions find --env current`
- **THEN** only `~/.claude` sessions SHALL be listed, not those of `~/.claude-work` or `~/.claude-work2`
- Source: `tests/test_env_matching.py::test_env_current_matches_only_that_directory`, `tests/test_session_accounting.py::test_env_current_resolves_claude_config_dir`

#### Scenario: --env current with no sessions there
- **WHEN** `CLAUDE_CONFIG_DIR` names a directory with no indexed sessions
- **THEN** the list SHALL be empty and the command SHALL succeed
- Source: `tests/test_env_matching.py::test_env_current_with_no_sessions_there_is_empty_not_an_error`

#### Scenario: --env current without CLAUDE_CONFIG_DIR
- **WHEN** the user runs `sessions recent --env current` (or `find` or `analytics`) and `CLAUDE_CONFIG_DIR` is not set
- **THEN** the system SHALL print `--env current requires CLAUDE_CONFIG_DIR to be set` and exit with status 1
- Source: `tests/test_session_accounting.py::test_env_current_without_claude_config_dir_is_an_error`

#### Scenario: Directory path
- **WHEN** the user passes `--env ~/.claude-work`, `~/.claude-work/projects` or `~/.claude-work/projects/`
- **THEN** only that directory's sessions SHALL be listed
- Source: `tests/test_env_matching.py::test_env_path_matches_that_directory_exactly`, `tests/test_env_matching.py::test_env_path_expands_home`

#### Scenario: Relative paths
- **WHEN** the user passes `--env ./.claude-work`, or `CLAUDE_CONFIG_DIR` is the relative `.claude-work` with `--env current`
- **THEN** it SHALL be resolved against the current directory and list only that directory's sessions
- Source: `tests/test_env_matching.py::test_env_relative_path_is_resolved_against_cwd`, `tests/test_env_matching.py::test_env_current_with_a_relative_config_dir`

#### Scenario: Path matching no environment
- **WHEN** the user passes a path no indexed session comes from, such as the old `--env /.claude/` workaround
- **THEN** the list SHALL be empty, and stderr SHALL say `No indexed sessions come from <dir>` and list the known directories; the exit status SHALL be 0
- Source: `tests/test_env_matching.py::test_env_path_matching_nothing_warns_with_known_dirs`

#### Scenario: Unknown name
- **WHEN** the user passes a name no indexed environment has, such as `--env pers`
- **THEN** the system SHALL print `No environment named 'pers'. Known: ` followed by the known names, comma-separated, and exit with status 1
- Source: `tests/test_env_matching.py::test_unknown_env_name_lists_the_known_ones`

## MODIFIED Requirements

### Requirement: Session display includes environment label
Session lists from `search`, `recent`, `find` and `resume` SHALL include an `env:<name>` label derived from the tail of `source_env` on each session whose `source_env` is set, whether or not other environments are present. The `analytics` by-environment section and `cost --by env` SHALL label their environment buckets the same way. `audit first-tool`, `report memory`, `files`, `tools` and `skills` SHALL NOT show an environment label.

#### Scenario: env label in output
- **WHEN** a session result has `source_env` of `/Users/craig/.claude-personal/projects`
- **THEN** the display SHALL include the label `env:personal` in the session summary line
- Source: `tests/test_cli_characterization.py::test_recent_excludes_automated_by_default`, `tests/test_analytics_breakdown.py::test_format_analytics_shows_breakdowns_and_cost_column`, `tests/test_session_accounting.py::test_env_name_filters_session_lists`

#### Scenario: env label derivation
- **WHEN** `source_env` is `/Users/craig/.claude-work/projects`
- **THEN** the label SHALL be `env:work` (a trailing `/` and `/projects` are dropped, then the last path segment is used with any `.claude-` prefix removed)
- Source: `tests/test_session_accounting.py::test_env_label`

#### Scenario: Default environment label
- **WHEN** `source_env` is `/Users/craig/.claude/projects`
- **THEN** the label SHALL be `env:claude`
- Source: `tests/test_session_accounting.py::test_env_label`

#### Scenario: Custom directory label
- **WHEN** `source_env` is a custom path such as `/custom/sessions`
- **THEN** the label SHALL be the last path segment unchanged, `env:sessions`
- Source: `tests/test_session_accounting.py::test_env_label`

#### Scenario: Newer report commands carry no label
- **WHEN** the user runs `sessions audit first-tool` or `sessions report memory`
- **THEN** the per-session lines SHALL show short ID, date, project or counts and title, with no `env:<name>` label
- Source: (untested): `session_index/cli.py` `_cmd_audit_first_tool`, `_print_memory_report`

## REMOVED Requirements

### Requirement: --env flag filters to a specific environment
**Reason**: A substring match let `--env current` with `~/.claude` match every sibling environment, `--env work` match `~/.claude-work2`, and `--env claude` match everything.
**Migration**: Use the exact name from the `env:<name>` label, a config directory path, or `current`. See "--env selects environments exactly". For the default environment, use `--env claude` instead of `--env /.claude/`.
