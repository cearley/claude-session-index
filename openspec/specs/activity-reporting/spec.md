# activity-reporting Specification

## Purpose

Defines active-time measurement (idle gaps excluded, split by local day) and the reports built on it: `sessions activity` for time reporting and `sessions analytics` for overall usage breakdowns.

## Requirements

### Requirement: Active time leaves out idle gaps
The system SHALL measure a session's active time as the sum of the gaps between consecutive timestamped transcript entries, leaving out entirely any gap longer than `idle_gap_minutes` (config, default 15). Active time SHALL be kept separate from the session's wall-clock duration. The setting is applied when a session is parsed, so a changed value reaches already-indexed sessions only when they are re-parsed. Field meanings are defined in `docs/DOMAIN.md` (Session, Activity by day).

#### Scenario: Long idle gap excluded
- **WHEN** a session spans about 95 minutes of wall-clock time, about 90 of which are one idle gap
- **THEN** its active time SHALL be 10 minutes or less while its duration stays 90 minutes or more
- Source: `tests/test_active_time.py::test_active_minutes_excludes_the_compaction_idle_gap`

#### Scenario: No idle gaps
- **WHEN** every entry in a session that stays within one local day is within the idle cutoff of the previous one
- **THEN** its active time SHALL equal its duration (each day's minutes are rounded down separately, so a multi-day session can come out slightly lower)
- Source: `tests/test_active_time.py::test_active_minutes_counts_closely_spaced_entries`

#### Scenario: No timestamps
- **WHEN** a transcript has no timestamped entries
- **THEN** the session SHALL have zero active minutes and zero active days
- Source: `tests/test_active_time.py::test_session_with_no_timestamps_has_zero_activity`

#### Scenario: Cutoff comes from config
- **WHEN** `idle_gap_minutes` is set in `~/.session-index/config.json`
- **THEN** sessions parsed afterward SHALL use that value as the cutoff
- Source: (untested): `session_index/indexer.py` `_parse_session` (passes `config.get_idle_gap_minutes()` to `parsing.scan_transcript`)

### Requirement: Active time is split by local calendar day
The system SHALL attribute active time to the local calendar day it happened on, splitting a gap that crosses local midnight proportionally between the days it spans. A session's per-day minutes SHALL sum to its total active minutes, and its active-day count SHALL be the number of distinct local days with timestamped entries.

#### Scenario: Gap within one day
- **WHEN** a 10-minute gap falls within a single day
- **THEN** all 600 seconds SHALL go to that day
- Source: `tests/test_activity_by_day.py::test_split_gap_within_one_day_goes_entirely_to_that_day`

#### Scenario: Gap across midnight
- **WHEN** a gap runs from 23:55 to 00:05
- **THEN** 5 minutes SHALL go to each day
- Source: `tests/test_activity_by_day.py::test_split_gap_crossing_midnight_is_split_proportionally`

#### Scenario: Gap spanning several days
- **WHEN** a gap runs from 23:00 on one day to 01:00 two days later
- **THEN** it SHALL be split across three days, one hour to each end day
- Source: `tests/test_activity_by_day.py::test_split_gap_spanning_multiple_full_days`

#### Scenario: Per-day totals agree with the session total
- **WHEN** a session is parsed
- **THEN** its per-day minutes SHALL sum exactly to its active minutes, and a session whose entries are seconds apart SHALL have exactly one day
- Source: `tests/test_activity_by_day.py::test_activity_by_day_minutes_sum_to_active_minutes`, `tests/test_activity_by_day.py::test_single_tight_session_has_exactly_one_day_bucket`, `tests/test_active_time.py::test_active_days_is_present_and_reasonable`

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

### Requirement: sessions activity output formats
The system SHALL print activity as an aligned table by default, or with `--format` as `json` (the full bucket rows including session IDs), `csv` (group columns, active minutes, HH:MM duration, session count, description), `md` (a Markdown table of group columns, duration and session count) or `freshbooks` (CSV with Date, Duration, Client/Project and Description columns). CSV output SHALL quote fields properly.

#### Scenario: JSON
- **WHEN** the user runs `sessions activity --format json`
- **THEN** the output SHALL include each bucket's `day`, `active_minutes` and `session_ids`
- Source: `tests/test_cli_characterization.py::test_activity_json`

#### Scenario: CSV
- **WHEN** the user runs `sessions activity --format csv`
- **THEN** the first line SHALL be `day,active_minutes,duration,session_count,description` followed by one row per day
- Source: `tests/test_cli_characterization.py::test_activity_csv`

#### Scenario: Markdown
- **WHEN** the user runs `sessions activity --format md`
- **THEN** the output SHALL be a `| day | duration | sessions |` table
- Source: `tests/test_cli_characterization.py::test_activity_md`

#### Scenario: FreshBooks
- **WHEN** the user runs `sessions activity --format freshbooks`
- **THEN** the output SHALL be `Date,Duration,Client/Project,Description` rows, using the bucket's clients for Client/Project, or its projects when it has no client
- Source: `tests/test_cli_characterization.py::test_activity_freshbooks`

### Requirement: sessions activity filters
The system SHALL narrow `sessions activity` to sessions whose project name or folder contains `--project` (or, for `--project .`, to the current folder's project) and whose client contains `--client`. It excludes automated sessions by default (see automated-sessions).

#### Scenario: --project .
- **WHEN** the user runs `sessions activity --project . --by project` from inside a project folder
- **THEN** only that project's sessions SHALL be counted
- Source: `tests/test_activity_query.py::test_cli_activity_dash_project_filters_by_cwds_project`

#### Scenario: Automated sessions left out
- **WHEN** an automated and a normal session both have activity
- **THEN** only the normal session SHALL be counted by default
- Source: `tests/test_activity_query.py::test_activity_excludes_automated_sessions_by_default`

#### Scenario: --client
- **WHEN** the user runs `sessions activity --client Acme`
- **THEN** only sessions whose client contains "Acme" SHALL be counted
- Source: (untested): `session_index/search.py` `SessionSearch.activity`

### Requirement: sessions analytics overview
The system SHALL, for `sessions analytics`, print a period label, an overview (session count, active and wall-clock hours, average active minutes and exchanges), time per client, sessions per project, a 14-day daily trend, top tools, week-over-week tool trends and the most-discussed topics. `--week` or `--month` (not both) SHALL limit all but the two trend sections, per "Period flags share one window rule".

#### Scenario: All-time overview
- **WHEN** the user runs `sessions analytics`
- **THEN** the system SHALL print `Session analytics — all time` and an overview line such as `📊 3 sessions · 0.1h active (1.6h wall-clock) · avg 1.7min active/session · avg 1.3 exchanges`, followed by the time-per-client, by-project, top-tools and topics sections
- Source: `tests/test_cli_characterization.py::test_analytics_overview`

#### Scenario: --week with no recent sessions
- **WHEN** the user runs `sessions analytics --week` and no session was active in the last 7 days
- **THEN** the system SHALL print `Session analytics — this week` and `📊 0 sessions · 0h active (0h wall-clock) · avg 0min active/session · avg 0 exchanges`
- Source: `tests/test_cli_characterization.py::test_analytics_week_is_empty_for_old_fixtures`, `tests/test_session_accounting.py::test_format_analytics_empty_period`

#### Scenario: --month
- **WHEN** the user runs `sessions analytics --month`
- **THEN** the period label SHALL be `this month` and only sessions active in the last 30 days SHALL be counted
- Source: (untested): `session_index/analyzer.py` `analytics`

#### Scenario: --week and --month together
- **WHEN** the user runs `sessions analytics --week --month`
- **THEN** argument parsing SHALL reject it with exit status 2
- Source: `tests/test_time_windows.py::test_analytics_week_and_month_are_exclusive`

### Requirement: sessions analytics breakdowns
The system SHALL include in `sessions analytics` a breakdown of sessions and active and wall-clock hours per environment (labelled `env:<name>`), sessions, messages and tokens per model, sessions and uses per skill, and calls, distinct tools and sessions per MCP server, where the server is the part of an `mcp__<server>__<fn>` tool name between `mcp__` and the next `__`. Non-MCP tools SHALL NOT appear in the MCP server breakdown.

#### Scenario: Per environment
- **WHEN** sessions are indexed from a personal and a work environment
- **THEN** the environment breakdown SHALL list each with its session count, shown as `env:personal` and `env:work`
- Source: `tests/test_analytics_breakdown.py::test_breaks_down_by_environment`, `tests/test_analytics_breakdown.py::test_format_analytics_shows_breakdowns_and_cost_column`, `tests/test_session_accounting.py::test_env_substring_filters_analytics` (`env:work`)

#### Scenario: Per model
- **WHEN** two sessions use different models
- **THEN** the model breakdown SHALL list each model with its sessions and total tokens
- Source: `tests/test_analytics_breakdown.py::test_breaks_down_by_model`

#### Scenario: Per skill
- **WHEN** a session invokes the `save-session` skill
- **THEN** the skill breakdown SHALL list `save-session` with one session
- Source: `tests/test_analytics_breakdown.py::test_breaks_down_by_skill`

#### Scenario: Per MCP server
- **WHEN** sessions call `mcp__basic-memory__bm_search`, `mcp__basic-memory__bm_read` and `mcp__plugin_browser-tools_playwright__browser_click`
- **THEN** the MCP breakdown SHALL list `basic-memory` (3 calls, 2 tools, 2 sessions) and `plugin_browser-tools_playwright`, and no entry for Read, Bash or Skill
- Source: `tests/test_analytics_breakdown.py::test_breaks_down_by_mcp_server_parsed_from_tool_name`

### Requirement: sessions analytics estimated cost
The system SHALL show an estimated cost in `sessions analytics`, as a total and as an `est_cost` column on the environment and model breakdowns, only when `price_table` is set in config. A model missing from the price table SHALL show `n/a` with a `*` and a footnote, and its tokens SHALL be left out of the cost rather than counted as zero. Cost SHALL NOT be shown per skill or MCP server.

#### Scenario: No price table
- **WHEN** `price_table` is empty
- **THEN** analytics SHALL show no `Estimated cost` line and no `est_cost` column
- Source: `tests/test_analytics_breakdown.py::test_no_cost_without_price_table`, `tests/test_analytics_breakdown.py::test_cli_analytics_cost_column_follows_config_price_table`

#### Scenario: Partly priced
- **WHEN** the price table covers one of two models used
- **THEN** the priced model and its environment SHALL show a cost such as `$0.0330`, the other model SHALL show `n/a*`, and the total SHALL cover only the priced model
- Source: `tests/test_analytics_breakdown.py::test_cost_with_price_table_reuses_n4_pricing`, `tests/test_analytics_breakdown.py::test_format_analytics_shows_breakdowns_and_cost_column` (the `*` footnote line is untested: `session_index/analyzer.py:744-745`)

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

### Requirement: sessions analytics reports active and wall-clock time
`sessions analytics` SHALL report active time (see "Active time leaves out idle gaps") as the main figure, with wall-clock time (start to last entry) beside it in parentheses, in the overview, time per client, by project, by environment and daily trend. A session with no stored active time SHALL count as 0 active minutes.

#### Scenario: Active first, wall-clock alongside
- **WHEN** two sessions each have 3 active and 62 wall-clock minutes
- **THEN** the overview SHALL read `📊 2 sessions · 0.1h active (2.1h wall-clock) · avg 3.0min active/session · avg 2.0 exchanges`, and the per-client, per-project, per-environment and daily-trend rows SHALL show `0.1h active (2.1h wall-clock)`
- Source: `tests/test_session_accounting.py::test_format_analytics_leads_with_active_time`, `tests/test_session_accounting.py::test_analytics_sums_active_minutes_alongside_wall_clock`

#### Scenario: Missing active time
- **WHEN** one of two sessions has no stored active time
- **THEN** it SHALL add 0 to the active total and still count toward the active average
- Source: `tests/test_session_accounting.py::test_analytics_treats_missing_active_minutes_as_zero`

### Requirement: sessions analytics filters apply to every section
The system SHALL narrow every `sessions analytics` section to sessions whose client contains `--client`, whose project (see session-metadata) contains `--project` (or the current folder's project for `--project .`) and whose environment matches `--env`, leaving out automated sessions by default. The daily trend and tool trends SHALL keep their own windows (14 days; this week vs last) instead of the period flag, on last activity.

#### Scenario: Trend sections honor filters
- **WHEN** the user runs `sessions analytics --project alpha`, `--client <name>` or `--env <name>`
- **THEN** the daily trend and tool trends SHALL count only the matching sessions
- Source: `tests/test_session_accounting.py::test_trends_honor_project_filter`, `tests/test_session_accounting.py::test_trends_honor_client_and_env_filters`

#### Scenario: Trend sections keep their own window
- **WHEN** the user runs `sessions analytics --week` and a matching session was active 10 days ago
- **THEN** the overview SHALL leave it out and the daily trend SHALL count it
- Source: `tests/test_session_accounting.py::test_trends_keep_their_own_window_under_a_period_flag`

#### Scenario: Tool trends use last activity
- **WHEN** a session started 10 days ago and was last active 2 days ago
- **THEN** its tool calls SHALL count as this week, not last week
- Source: `tests/test_session_accounting.py::test_tool_trends_count_a_session_by_last_activity`

#### Scenario: Automated sessions only on request
- **WHEN** an automated session used an MCP server and skill no other session used
- **THEN** that server and skill SHALL appear in the breakdowns only with `--include-automated`
- Source: `tests/test_analytics_breakdown.py::test_breakdowns_include_automated_sessions_only_on_request`

#### Scenario: --client
- **WHEN** the user runs `sessions analytics --client Acme`
- **THEN** every section SHALL count only sessions whose client contains "Acme"
- Source: `tests/test_session_accounting.py::test_trends_honor_client_and_env_filters` (trends only; the other sections are untested: `session_index/analyzer.py` `_analytics_filters`)

#### Scenario: --project
- **WHEN** the user runs `sessions analytics --project demo`
- **THEN** every section SHALL count only sessions whose project name or folder contains "demo"
- Source: `tests/test_session_accounting.py::test_trends_honor_project_filter`

### Requirement: Analytics and activity group projects by identity
The by-project section of `sessions analytics` and `sessions activity --by project` SHALL put sessions in one bucket per project identity (`project_id`, else the legacy `project_name`) and label it with the project's name (`projects.name`, else the id's last path segment, else `project_name`). Field meanings are defined in `docs/DOMAIN.md` (Project).

#### Scenario: Two folders, one project
- **WHEN** two sessions come from differently named project folders whose working directories resolve to the same `project_id`
- **THEN** analytics' by-project section and `activity --by project` SHALL each show one row of 2 sessions, labelled with the project's name
- Source: `tests/test_session_accounting.py::test_analytics_by_project_groups_by_project_identity`, `tests/test_session_accounting.py::test_activity_by_project_groups_by_project_identity`

#### Scenario: Label is the project name
- **WHEN** a session's folder is `-Users-testuser-work-demo-project` and its project is named `demo project`
- **THEN** `sessions activity --by project` SHALL label its row `demo project`
- Source: `tests/test_activity_query.py::test_cli_activity_dash_project_filters_by_cwds_project`

### Requirement: Active time leaves subagents out
Active time in `sessions activity`, `sessions analytics` and every other time total SHALL count sessions' own transcripts only, never their subagent transcripts (subagent-transcripts), because a subagent's time overlaps its parent's.

#### Scenario: Child time not counted
- **WHEN** a session has 10 active minutes and its child 8, on the same day
- **THEN** `sessions activity` SHALL report 10 minutes for that day
- Source: `tests/test_subagents_not_sessions.py::test_child_time_not_counted` (written in this change)
