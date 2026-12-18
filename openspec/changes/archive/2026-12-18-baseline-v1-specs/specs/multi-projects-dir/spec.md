## MODIFIED Requirements

### Requirement: Session display includes environment label
Session lists from `search`, `recent`, `find` and `resume` SHALL include an `env:<name>` label derived from the tail of `source_env` on each session whose `source_env` is set, whether or not other environments are present. The `analytics` by-environment section and `cost --by env` SHALL label their environment buckets the same way. `audit first-tool`, `report memory`, `files`, `tools` and `skills` SHALL NOT show an environment label.

#### Scenario: env label in output
- **WHEN** a session result has `source_env` of `/Users/craig/.claude-personal/projects`
- **THEN** the display SHALL include the label `env:personal` in the session summary line
- Source: `tests/test_cli_characterization.py::test_recent_excludes_automated_by_default`, `tests/test_analytics_breakdown.py::test_format_analytics_shows_breakdowns_and_cost_column`

#### Scenario: env label derivation
- **WHEN** `source_env` is `/Users/craig/.claude-work/projects`
- **THEN** the label SHALL be `env:work` (a trailing `/projects` is dropped, then the last path segment is used with any `.claude-` prefix removed)
- Source: (untested): `session_index/cli.py` `_env_label`

#### Scenario: Default environment label
- **WHEN** `source_env` is `/Users/craig/.claude/projects`
- **THEN** the label SHALL be `env:claude`
- Source: (untested): `session_index/cli.py` `_env_label`

#### Scenario: Custom directory label
- **WHEN** `source_env` is a custom path such as `/custom/sessions`
- **THEN** the label SHALL be the last path segment unchanged, `env:sessions`
- Source: (untested): `session_index/cli.py` `_env_label`

#### Scenario: Newer report commands carry no label
- **WHEN** the user runs `sessions audit first-tool` or `sessions report memory`
- **THEN** the per-session lines SHALL show short ID, date, project or counts and title, with no `env:<name>` label
- Source: (untested): `session_index/cli.py` `_cmd_audit_first_tool`, `_print_memory_report`
