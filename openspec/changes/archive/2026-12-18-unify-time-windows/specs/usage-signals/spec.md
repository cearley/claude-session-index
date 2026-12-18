## ADDED Requirements

### Requirement: Cost can be limited to a recently active period
`sessions cost` SHALL accept one of `--week` (last 7 days), `--month` (last 30 days) or `--days N` (N ≥ 1), keeping sessions active in that window (see activity-reporting, "Period flags share one window rule"), and SHALL print `No token usage in range.` when nothing matches.

#### Scenario: Last-activity cutoff
- **WHEN** two sessions fall on different days and the cutoff lies between them
- **THEN** only the later session SHALL be counted (the next scenario covers a session that started before the cutoff)
- Source: `tests/test_cost_query.py::test_cost_since_filters_by_last_activity`

#### Scenario: Started before the window, active in it
- **WHEN** a session started 10 days ago and was last active 2 days ago
- **THEN** `sessions cost --week` SHALL count its tokens
- Source: `tests/test_time_windows.py::test_cost_week_counts_a_session_active_this_week`

#### Scenario: Empty period
- **WHEN** the user runs `sessions cost --week` and every session is older
- **THEN** the CLI SHALL print exactly `No token usage in range.`
- Source: `tests/test_cost_query.py::test_cli_cost_week_is_empty_for_old_fixtures`

#### Scenario: Period flags are exclusive
- **WHEN** the user passes two of `--week`, `--month` and `--days`
- **THEN** argument parsing SHALL reject the command
- Source: (untested): `session_index/cli.py` `main` (mutually exclusive group for `cost`)

## MODIFIED Requirements

### Requirement: Friction report counts sessions with each signal
`sessions friction` SHALL show, per project (`--by project`, the default) or per skill (`--by skill`), how many sessions there are and how many had at least one of each signal. It SHALL leave out sessions whose counts were never measured, and `--days N` SHALL keep sessions active in that window (see activity-reporting, "Period flags share one window rule").

#### Scenario: By project
- **WHEN** four friction fixtures in one project are indexed
- **THEN** the row SHALL show 4 sessions, 2 interrupted, 1 with tool errors, 1 that asked the user and 1 corrected, in that column order
- Source: `tests/test_friction_signals.py::test_friction_by_project_counts_sessions_with_each_signal`, `tests/test_friction_signals.py::test_cli_friction_by_project`

#### Scenario: By skill
- **WHEN** only one session used a skill (`/review`)
- **THEN** `--by skill` SHALL show only a `/review` row; sessions without a skill have no row, and a session with several skills counts under each
- Source: `tests/test_friction_signals.py::test_friction_by_skill_groups_through_session_skills`, `tests/test_friction_signals.py::test_cli_friction_by_skill_and_days` (the several-skills clause is untested: `session_index/search.py:594-597`)

#### Scenario: Unmeasured sessions
- **WHEN** a session's friction counts are empty because it was not parsed since friction counting was added
- **THEN** it SHALL be left out of the report rather than counted as friction-free
- Source: `tests/test_friction_signals.py::test_friction_leaves_out_rows_not_parsed_since_n8`

#### Scenario: Empty period
- **WHEN** `--days 7` matches no session
- **THEN** the CLI SHALL print exactly `No sessions in range.`
- Source: `tests/test_friction_signals.py::test_cli_friction_by_skill_and_days`, `tests/test_friction_signals.py::test_friction_since_filters_on_last_activity`

## REMOVED Requirements

### Requirement: Cost can be limited to a recent period
**Reason**: It filtered on start time and treated `--days 0` as all time. Both were replaced by the shared window rule.
**Migration**: See "Cost can be limited to a recently active period". To mean "all time", leave out `--days`.
