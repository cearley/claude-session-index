## ADDED Requirements

### Requirement: Period flags share one window rule
Every period flag (`--week` = 7 days, `--month` = 30 days, `--days N`) on `find`, `analytics`, `cost`, `friction` and `report memory` SHALL keep the sessions whose last activity (`end_time`, else `start_time`) is on or after a cutoff that many days before now, computed in UTC. `--days` SHALL be a whole number of at least 1; omitting it gives the command's default.

#### Scenario: Session active in the window but started before it
- **WHEN** a session started 10 days ago and was last active 2 days ago
- **THEN** `find --week`, `find --days 3`, `cost --week`, `friction --days 7` and `analytics --week` SHALL all include it
- Source: `tests/test_time_windows.py::test_find_week_counts_a_session_active_this_week`, `tests/test_time_windows.py::test_find_days_counts_a_session_active_in_the_window`, `tests/test_time_windows.py::test_cost_week_counts_a_session_active_this_week`, `tests/test_time_windows.py::test_friction_days_counts_a_session_active_in_the_window`, `tests/test_time_windows.py::test_analytics_week_counts_a_session_active_this_week`

#### Scenario: Cutoff is UTC
- **WHEN** local time is 8 hours behind UTC and a session was last active 7 days and 3 hours ago
- **THEN** `find --week` SHALL NOT list it and `analytics --week` SHALL count 0 sessions
- Source: `tests/test_time_windows.py::test_week_cutoff_is_utc_not_local`

#### Scenario: --days below 1
- **WHEN** the user passes `--days 0` or a negative value to `cost`, `friction`, `report memory` or `find`
- **THEN** argument parsing SHALL reject it with exit status 2 and a message containing `must be at least 1`
- Source: `tests/test_time_windows.py::test_days_below_one_is_a_usage_error`

#### Scenario: Two period flags together
- **WHEN** the user passes `--week` with `--days` to `find`, or `--week` with `--month` to `analytics`
- **THEN** argument parsing SHALL reject it with exit status 2
- Source: `tests/test_time_windows.py::test_find_week_and_days_are_exclusive`, `tests/test_time_windows.py::test_analytics_week_and_month_are_exclusive`

## MODIFIED Requirements

### Requirement: sessions analytics overview
The system SHALL, for `sessions analytics`, print a period label, an overview (session count, total hours, average minutes and exchanges), time per client, sessions per project, a 14-day daily trend, top tools, week-over-week tool trends and the most-discussed topics. Hours and minutes SHALL be wall-clock duration, not active time. `--week` or `--month` (not both) SHALL limit all but the two trend sections, per "Period flags share one window rule".

#### Scenario: All-time overview
- **WHEN** the user runs `sessions analytics`
- **THEN** the system SHALL print `Session analytics — all time` and an overview line such as `📊 3 sessions · 1.6h total · avg 31.7min/session · avg 1.3 exchanges`, followed by the time-per-client, by-project, top-tools and topics sections
- Source: `tests/test_cli_characterization.py::test_analytics_overview`

#### Scenario: --week with no recent sessions
- **WHEN** the user runs `sessions analytics --week` and no session was active in the last 7 days
- **THEN** the system SHALL print `Session analytics — this week` and `📊 0 sessions · 0h total · avg 0min/session · avg 0 exchanges`
- Source: `tests/test_cli_characterization.py::test_analytics_week_is_empty_for_old_fixtures`

#### Scenario: --month
- **WHEN** the user runs `sessions analytics --month`
- **THEN** the period label SHALL be `this month` and only sessions active in the last 30 days SHALL be counted
- Source: (untested): `session_index/analyzer.py` `analytics`

#### Scenario: --week and --month together
- **WHEN** the user runs `sessions analytics --week --month`
- **THEN** argument parsing SHALL reject it with exit status 2
- Source: `tests/test_time_windows.py::test_analytics_week_and_month_are_exclusive`

### Requirement: sessions activity groups by day, project or both
The system SHALL group active time by local day by default, by project with `--by project`, or by both with `--by day,project` (either order), newest (or reverse-alphabetical) bucket first. Each bucket SHALL carry its total active minutes, its session count, and the IDs and titles of the sessions in it as evidence. Any other `--by` value SHALL be a usage error.

#### Scenario: Group by day
- **WHEN** the user runs `sessions activity`
- **THEN** each line SHALL show the day, the active time as HH:MM, `(N sessions)` and the session titles, newest day first
- Source: `tests/test_cli_characterization.py::test_activity_default_table`, `tests/test_activity_query.py::test_activity_by_day_includes_evidence_session_ids`

#### Scenario: Group by project
- **WHEN** the user runs `sessions activity --by project`
- **THEN** each bucket SHALL be a project, summed across days, with no day column
- Source: `tests/test_activity_query.py::test_activity_by_project_groups_across_days`

#### Scenario: Group by day and project
- **WHEN** the user runs `sessions activity --by day,project` or `--by project,day`
- **THEN** each bucket SHALL be one project on one day, labelled `<day> / <project>`
- Source: `tests/test_time_windows.py::test_activity_by_accepts_valid_groupings`

#### Scenario: Unrecognized grouping
- **WHEN** `--by` is empty or names anything other than `day` or `project` (for example `bogus` or `day,bogus`), or repeats a value (`day,day`)
- **THEN** argument parsing SHALL reject it with exit status 2, naming the valid values
- Source: `tests/test_time_windows.py::test_activity_by_rejects_unknown_groupings`

### Requirement: sessions activity reports a date range
The system SHALL, for `sessions activity`, report active time over all days by default, over the last 7 local days including today with `--week`, over the 7 days before that with `--last-week`, and over an inclusive `--from`/`--to` date range (either end optional) when either is given, which overrides `--week`/`--last-week`. Activity ranges are local calendar days, unlike the rolling UTC windows of "Period flags share one window rule".

#### Scenario: Default is all time
- **WHEN** the user runs `sessions activity` with no range flags
- **THEN** the system SHALL list every local day that has an activity-by-day row, including days whose active time rounds down to `00:00`, up to 200 buckets
- Source: `tests/test_cli_characterization.py::test_activity_default_table`

#### Scenario: --week with no recent activity
- **WHEN** the user runs `sessions activity --week` and nothing happened in the last 7 days
- **THEN** the system SHALL print exactly `No activity in range.`
- Source: `tests/test_cli_characterization.py::test_activity_week_is_empty_for_old_fixtures`

#### Scenario: --last-week
- **WHEN** the user runs `sessions activity --last-week`
- **THEN** the system SHALL report the days from 13 days ago through 7 days ago
- Source: `tests/test_time_windows.py::test_activity_last_week_is_the_seven_days_before_this_week`

#### Scenario: Explicit dates
- **WHEN** the user runs `sessions activity --from 2026-12-01 --to 2026-12-07 --week`
- **THEN** the system SHALL report 2026-12-01 through 2026-12-07 inclusive and ignore `--week`
- Source: `tests/test_time_windows.py::test_activity_from_to_is_inclusive` (inclusive range); the `--week` override is untested: `session_index/cli.py` `_activity_date_range`
