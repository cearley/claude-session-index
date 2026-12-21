# usage-signals Specification

## Purpose

Defines usage and workflow-health reports: token use, cache-hit rate and estimated cost (`sessions cost`), friction counts (`sessions friction`), and basic-memory overhead (`sessions report memory`).

## Requirements

### Requirement: Cost rolls up token usage per bucket
`sessions cost` SHALL sum input, output, cache-write and cache-read tokens per bucket, with the number of sessions in each, grouped by `--by model` (the default), `project`, `env` or `day`. A streamed response that repeats one message ID across several transcript entries SHALL be counted once. Field meanings are defined in `docs/DOMAIN.md` (Model usage).

#### Scenario: Streamed duplicate counted once
- **WHEN** a session has two assistant messages, one of them repeated as a streamed duplicate
- **THEN** `cost(by="model")` SHALL return one row whose token sums count each message ID once
- Source: `tests/test_cost_query.py::test_cost_by_model_sums_tokens_and_cache_hit_rate`

#### Scenario: Rollup matches the stored per-model totals
- **WHEN** a session's usage is repeated across three entries of one message ID
- **THEN** `cost(by="project")` SHALL equal the session's deduped per-model totals, not the raw per-entry sum
- Source: `tests/test_cost_query.py::test_cost_rollup_matches_deduped_session_models_totals`

#### Scenario: Group by environment
- **WHEN** the user groups by `env`
- **THEN** rows SHALL be keyed by the projects directory the sessions came from, and the CLI SHALL show it as an `env:<name>` label
- Source: `tests/test_cost_query.py::test_cost_by_env_groups_by_source_env`; CLI label (untested): `session_index/cli.py` `_print_cost_table`

#### Scenario: Group by day
- **WHEN** the user groups by `day`
- **THEN** each session's tokens SHALL all go to the local date its session started on
- Source: `tests/test_cost_query.py::test_cost_by_day_buckets_by_session_local_start_date`

### Requirement: Cost reports a cache-hit rate
The system SHALL report each bucket's cache-hit rate as cache-read tokens divided by cache-read plus input tokens, and SHALL report no rate (shown as `-`) when both are zero.

#### Scenario: Rate shown as a percentage
- **WHEN** a bucket has 80 cache-read and 20 input tokens
- **THEN** its rate SHALL be 0.8 and the CLI SHALL show `80.0%`
- Source: `tests/test_cost_query.py::test_cost_by_model_sums_tokens_and_cache_hit_rate`, `tests/test_cost_query.py::test_cli_cost_by_model_omits_cost_column_by_default`

#### Scenario: Nothing to divide by
- **WHEN** a model bucket (e.g. `<synthetic>`) has no input or cache-read tokens
- **THEN** its rate SHALL be absent, while a model with input but no cache reads SHALL have rate 0.0
- Source: `tests/test_cost_query.py::test_cost_cache_hit_rate_is_none_without_input_or_cache_reads`

### Requirement: Estimated cost appears only with a price table
The system SHALL show an estimated-cost column only when `price_table` in config has entries; with none, the column SHALL be left out, not shown as zero. Each model SHALL be priced by its longest matching name prefix, and models with tokens but no price SHALL be flagged rather than priced at zero.

#### Scenario: No price table
- **WHEN** `price_table` is empty (the default)
- **THEN** `sessions cost` output SHALL contain no `est_cost` column and no `$` amounts
- Source: `tests/test_cost_query.py::test_cli_cost_by_model_omits_cost_column_by_default`, `tests/test_cost_query.py::test_get_price_table_defaults_to_empty`

#### Scenario: Prefix-priced model
- **WHEN** `price_table` has an entry for `claude-sonnet-5` and the session used `claude-sonnet-5-20261001`
- **THEN** the bucket's estimated cost SHALL be its tokens times those per-million rates, and the CLI SHALL show an `est_cost` column
- Source: `tests/test_cost_query.py::test_cost_with_price_table_adds_estimated_cost`, `tests/test_cost_query.py::test_cli_cost_shows_cost_column_with_price_table`, `tests/test_cost_query.py::test_get_price_table_reads_config`

#### Scenario: Unpriced model
- **WHEN** a bucket's only model has tokens but no matching price entry
- **THEN** its estimated cost SHALL be absent, the model SHALL be listed as unpriced, and the CLI SHALL show `n/a*` with a footnote that unpriced models are excluded
- Source: `tests/test_cost_query.py::test_cost_with_price_table_flags_unpriced_models`; CLI marker (untested): `session_index/cli.py` `_format_cost`, `_print_cost_table`

#### Scenario: Zero-token model
- **WHEN** an unpriced model in the bucket carries no tokens
- **THEN** it SHALL NOT be listed as unpriced
- Source: `tests/test_cost_query.py::test_cost_with_price_table_ignores_zero_token_unpriced_models`

#### Scenario: Longest prefix wins
- **WHEN** `price_table` has keys `claude-opus` and `claude-opus-5` and a session used `claude-opus-5-5`
- **THEN** that model SHALL be priced with the `claude-opus-5` rates
- Source: (untested) `session_index/search.py:88-91`

### Requirement: Sessions carry four friction counts
On each parse the system SHALL count a session's interrupts, tool errors, AskUserQuestion calls and corrections. Field meanings are defined in `docs/DOMAIN.md` (Session, friction signals).

#### Scenario: Interrupt marker
- **WHEN** a user entry starts `[Request interrupted by user`
- **THEN** it SHALL count as an interrupt, but a tool result that only quotes that text SHALL NOT
- Source: `tests/test_friction_signals.py::test_interrupt_marker_is_counted`, `tests/test_friction_signals.py::test_marker_quoted_inside_a_tool_result_is_not_an_interrupt`

#### Scenario: Tool errors and rejections
- **WHEN** a Bash call fails and the user rejects an Edit, both results marked as errors, and Claude also returns an API-error reply
- **THEN** the session SHALL have 2 tool errors (the API error not counted) and 1 interrupt from the rejection marker
- Source: `tests/test_friction_signals.py::test_tool_results_with_is_error_are_counted`, `tests/test_friction_signals.py::test_tool_rejection_marker_counts_as_an_interrupt`

#### Scenario: AskUserQuestion
- **WHEN** Claude calls AskUserQuestion once
- **THEN** the session SHALL have 1 AskUserQuestion count
- Source: `tests/test_friction_signals.py::test_ask_user_question_calls_are_counted`

#### Scenario: Counts are stored
- **WHEN** the friction fixtures are indexed
- **THEN** each session's four counts SHALL be stored, and a session with none SHALL have zeros
- Source: `tests/test_friction_signals.py::test_friction_counts_are_persisted`, `tests/test_friction_signals.py::test_sessions_without_friction_count_zero`

### Requirement: Corrections match configured phrases
The system SHALL count a real user turn (not a slash command) as a correction when it contains any phrase from config `correction_patterns`, ignoring case and treating curly apostrophes as straight ones. A configured list SHALL replace the default phrases, not extend them.

#### Scenario: Default phrases
- **WHEN** the user types "No, I meant …" and "That’s not right …" (curly apostrophe), and a slash command's arguments contain a phrase
- **THEN** the session SHALL have 2 corrections
- Source: `tests/test_friction_signals.py::test_correction_patterns_match_real_turns_case_and_apostrophe_insensitively`, `tests/test_friction_signals.py::test_get_correction_patterns_defaults`

#### Scenario: Custom phrases
- **WHEN** `correction_patterns` is set in config
- **THEN** only those phrases SHALL count, and an empty list SHALL count none
- Source: `tests/test_friction_signals.py::test_get_correction_patterns_reads_config`, `tests/test_friction_signals.py::test_correction_patterns_come_from_the_caller`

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

### Requirement: Memory report measures basic-memory call overhead
`sessions report memory` SHALL report, for sessions with tool calls that were last active in the past `--days` days (default 30), how many ordinary tool calls each made, how many were basic-memory calls (tool name contains `basic-memory`), and how many of those fell within its first `--within` calls (default 10). It SHALL print window totals, then list up to `-n` (default 20) sessions that used basic-memory, most calls first.

#### Scenario: Counts per session
- **WHEN** a session calls Read, two basic-memory tools and Grep
- **THEN** it SHALL show 4 tool calls and 2 memory calls
- Source: `tests/test_memory_report.py::test_counts_memory_calls_and_total_tool_calls`

#### Scenario: Other memory tools do not count
- **WHEN** a session calls another plugin's memory tool
- **THEN** it SHALL show 0 memory calls
- Source: `tests/test_memory_report.py::test_only_basic_memory_tools_match_not_other_memory_tools`

#### Scenario: Agent and Skill calls are not tool calls
- **WHEN** a session calls Agent, Skill, Read and a basic-memory tool, with `--within 2`
- **THEN** it SHALL show 2 tool calls and 1 early memory call
- Source: `tests/test_memory_report.py::test_agent_and_skill_calls_are_not_tool_calls`

#### Scenario: Early versus later calls
- **WHEN** a session's calls are memory, Read, Grep, memory, memory
- **THEN** it SHALL show 3 memory calls, 1 of them early with `--within 2` and 2 with `--within 4`
- Source: `tests/test_memory_report.py::test_first_k_vs_later_classification`

#### Scenario: Window on last activity
- **WHEN** one session is 2 days old and one is 60 days old
- **THEN** a 30-day window SHALL include only the recent one
- Source: `tests/test_memory_report.py::test_sessions_outside_the_window_are_excluded`

#### Scenario: CLI summary
- **WHEN** the user runs `sessions report memory --days 30 --within 2`
- **THEN** the CLI SHALL print lines like `1 of 2 sessions used basic-memory`, `2 of 6 tool calls (33.3%)` and `1 within the first 2 tool calls`, list only sessions that used basic-memory, and note that per-call token cost isn't shown
- Source: `tests/test_memory_report.py::test_report_memory_cli` (the token-cost note is untested: `session_index/cli.py:392`)

#### Scenario: No tool calls in range
- **WHEN** no session in the window made a tool call
- **THEN** the CLI SHALL print `No sessions with tool calls in range.`
- Source: (untested): `session_index/cli.py` `_cmd_report_memory`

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

### Requirement: Cost and friction group projects by identity
`sessions cost --by project` and `sessions friction --by project` SHALL put sessions in one bucket per project identity (`project_id`, else the legacy `project_name` for a row without one) and label it with the project's name (`projects.name`, else the id's last path segment, else `project_name`). Estimated cost SHALL be priced per identity bucket. Field meanings are defined in `docs/DOMAIN.md` (Project).

#### Scenario: Two folders, one project
- **WHEN** two sessions come from differently named project folders whose working directories resolve to the same `project_id`
- **THEN** `cost(by="project")` and `friction(by="project")` SHALL each return one row for both, labelled with the project's name
- Source: `tests/test_session_accounting.py::test_cost_by_project_groups_by_project_identity`, `tests/test_session_accounting.py::test_friction_by_project_groups_by_project_identity`, `tests/test_session_accounting.py::test_cli_cost_by_project_shows_the_project_name`

#### Scenario: Cost priced per identity bucket
- **WHEN** a price table is set and the same two sessions are grouped by project
- **THEN** the one row's estimated cost SHALL cover both sessions' tokens
- Source: `tests/test_session_accounting.py::test_cost_by_project_prices_the_identity_bucket`

#### Scenario: Missing project record
- **WHEN** a session's `projects` row is missing
- **THEN** its bucket SHALL be labelled with the last path segment of its id, for example `api` for `/x/clienta/api`
- Source: `tests/test_session_accounting.py::test_project_label_is_the_ids_last_segment_when_projects_row_is_missing`

#### Scenario: Row without a project identity
- **WHEN** a session has no `project_id`
- **THEN** it SHALL be grouped and labelled by its `project_name`
- Source: `tests/test_session_accounting.py::test_project_label_falls_back_to_project_name_without_identity`

### Requirement: Cost and friction with --agents
`sessions cost` and `sessions friction` SHALL count only sessions' own transcripts by default. With `--agents`, `cost` SHALL add each child's tokens (subagent-transcripts) to its session's bucket, and `friction` SHALL count a session as having a signal when the session or any of its children has it. Session counts, `--by` buckets and every filter and period flag SHALL still be decided by the session, not the child.

#### Scenario: Cost with and without children
- **WHEN** a session used 100 output tokens and its child 50 of the same model
- **THEN** `sessions cost` SHALL show 100 output tokens for that model and `sessions cost --agents` 150, both with a session count of 1
- Source: `tests/test_cli_agents.py::test_cost_agents_flag` (written in this change)

#### Scenario: Friction from a child
- **WHEN** only a session's child has a tool error
- **THEN** `sessions friction` SHALL count no session with tool errors and `sessions friction --agents` one
- Source: `tests/test_cli_agents.py::test_friction_agents_flag` (written in this change)

#### Scenario: Tokens and estimated cost agree
- **WHEN** `price_table` has a rate for the model and `sessions cost --agents` runs on that session
- **THEN** the estimated cost SHALL be computed from the same 150 output tokens the row shows
- Source: `tests/test_cli_agents.py::test_cost_agents_prices_children` (written in this change)
