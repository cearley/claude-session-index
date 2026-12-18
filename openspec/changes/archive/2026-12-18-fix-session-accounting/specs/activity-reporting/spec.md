## ADDED Requirements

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

## MODIFIED Requirements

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

## REMOVED Requirements

### Requirement: sessions analytics filters
**Reason**: The daily trend and tool trends now take the same filters as every other section, so "These filters SHALL NOT apply to the daily trend or tool trends" and its scenario "Trend sections ignore filters" no longer hold.
**Migration**: See "sessions analytics filters apply to every section". To see trends across all sessions, drop the filters and pass `--include-automated`.
