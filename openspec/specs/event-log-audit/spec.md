# event-log-audit Specification

## Purpose

Defines the ordered per-session event log (prompts, tool calls, agents, skills, compactions, errors) and `sessions audit first-tool`, which finds sessions that didn't call a given tool early on.

## Requirements

### Requirement: Transcript entries become ordered events
The system SHALL record, for each indexed session, an ordered log of events of eight kinds: a real user prompt (`user`), a slash command (`slash`), an interrupt marker (`interrupt`), an ordinary tool call (`tool`), a subagent call (`agent`), a skill call (`skill`), a compaction (`compact`) and a failure (`error`). Field meanings are defined in `docs/DOMAIN.md` (Ordered event log).

#### Scenario: Real prompt
- **WHEN** a transcript contains a real user prompt
- **THEN** the log SHALL contain a `user` event with no name, the cleaned prompt as its detail and the entry's timestamp
- Source: `tests/test_session_events.py::test_real_user_prompt_is_a_user_event`

#### Scenario: Slash command
- **WHEN** the user runs a slash command
- **THEN** the log SHALL contain a `slash` event named by the command, including its leading `/`
- Source: `tests/test_session_events.py::test_slash_command_is_a_slash_event_named_by_command`

#### Scenario: Ordinary tool call
- **WHEN** Claude calls a tool other than Agent, Task or Skill
- **THEN** the log SHALL contain a `tool` event named by the tool, with the call's first path, command, pattern, URL, query or description as a short detail
- Source: `tests/test_session_events.py::test_plain_tool_use_is_a_tool_event_with_short_detail`

#### Scenario: Subagent and skill calls
- **WHEN** Claude calls Agent (or Task), or calls Skill with a skill name
- **THEN** the log SHALL contain an `agent` event named by the subagent type, or a `skill` event named by the skill, and no `tool` event for that call
- Source: `tests/test_session_events.py::test_agent_tool_use_is_an_agent_event_named_by_subagent_type`, `tests/test_session_events.py::test_skill_tool_use_is_a_skill_event_named_by_skill`

#### Scenario: Interrupt
- **WHEN** the transcript has a `[Request interrupted by user]` entry
- **THEN** the log SHALL contain an `interrupt` event carrying the marker text
- Source: `tests/test_session_events.py::test_interrupt_marker_is_an_interrupt_event`

#### Scenario: Compaction
- **WHEN** the transcript has a compaction boundary marker, or a legacy summary entry
- **THEN** the log SHALL contain a `compact` event, named by the compaction trigger (`manual` or `auto`) when the marker gives one
- Source: `tests/test_session_events.py::test_compact_boundary_is_a_compact_event_named_by_trigger`, `tests/test_session_events.py::test_legacy_summary_entry_is_a_compact_event`

#### Scenario: Failed tool result and API error
- **WHEN** a tool result is marked as an error, or Claude's reply is an API-error placeholder
- **THEN** the log SHALL contain an `error` event named by the failing tool (or `api_error`) with the error text as detail
- Source: `tests/test_session_events.py::test_failed_tool_result_and_api_error_are_error_events`

### Requirement: Only meaningful entries produce events
The system SHALL NOT log an event for harness noise, injected skill bodies, compaction-summary user entries or successful tool results, and SHALL cap every event's detail at 100 characters.

#### Scenario: Noise is skipped
- **WHEN** the events fixture's 17 entries are scanned
- **THEN** only 11 events SHALL be logged
- Source: `tests/test_session_events.py::test_noise_successful_tool_results_and_compaction_summaries_emit_nothing`

#### Scenario: Long detail
- **WHEN** a user prompt is 500 characters long
- **THEN** its event's detail SHALL be 100 characters
- Source: `tests/test_session_events.py::test_detail_is_capped`

### Requirement: Event order is transcript order
The system SHALL number a session's events 0, 1, 2, … in transcript order and SHALL use that number, not the timestamp, as the order, so events that share a timestamp keep their order.

#### Scenario: Mixed kinds in order
- **WHEN** a transcript is scanned
- **THEN** event numbers SHALL be consecutive from 0 and the kinds SHALL appear in the order their entries do
- Source: `tests/test_session_events.py::test_events_are_in_transcript_order_with_strictly_increasing_seq`

#### Scenario: Two tool calls in one reply
- **WHEN** one assistant entry contains a Grep call followed by a Glob call, both with the same timestamp
- **THEN** Grep SHALL be event 0 and Glob event 1
- Source: `tests/test_session_events.py::test_seq_orders_events_that_share_a_timestamp`

### Requirement: The event log is rebuilt on every re-index
The system SHALL replace a session's whole event log each time the session is indexed, so the stored log always matches the current transcript, and SHALL do this without touching hook-captured topics.

#### Scenario: Index writes events
- **WHEN** a session is indexed
- **THEN** its events SHALL be stored in order
- Source: `tests/test_session_events.py::test_events_are_written_on_index`

#### Scenario: Re-index removes stale rows
- **WHEN** a stored log has an extra row and the session is indexed again
- **THEN** the stored log SHALL equal the freshly scanned one, with the extra row gone
- Source: `tests/test_session_events.py::test_reindex_replaces_events_rather_than_appending`, `tests/test_hook_topics_survive_reindex.py::test_forced_reindex_replaces_session_events_but_keeps_hook_topics`

#### Scenario: Transcript grew
- **WHEN** a user prompt is appended to a transcript and the session is re-indexed
- **THEN** the log SHALL gain one `user` event at the end
- Source: `tests/test_session_events.py::test_reindex_reflects_a_changed_transcript`

### Requirement: First-tool audit lists sessions that skipped a tool
`sessions audit first-tool --match <substring>` SHALL list the sessions where no tool name containing the substring (matched literally, ignoring ASCII case) appears among the session's first N ordinary tool calls, where N is `--within` (default 10). Results SHALL be newest first, up to `-n` (default 50).

#### Scenario: Late or missing match
- **WHEN** sessions call the matched tool third, first, never, and one makes no tool calls at all, and the audit runs with `--within 2`
- **THEN** it SHALL list the "third" and "never" sessions, and with `--within 3` only the "never" session
- Source: `tests/test_session_events.py::test_audit_lists_sessions_without_a_match_in_the_first_n_tool_calls`

#### Scenario: Underscore is literal
- **WHEN** a session's only tool is `mcp__other__bmXsearch` and the audit runs with `--match bm_search`
- **THEN** the session SHALL be listed, because `_` matches only a literal underscore
- Source: `tests/test_search_and_id_lookup.py::test_audit_match_underscore_is_literal`

#### Scenario: CLI output
- **WHEN** the user runs `sessions audit first-tool --match basic-memory --within 2` and one session qualifies
- **THEN** the CLI SHALL print `1 sessions without 'basic-memory' in their first 2 tool calls` followed by one line per session with its short ID
- Source: `tests/test_session_events.py::test_audit_cli`

#### Scenario: Nothing qualifies
- **WHEN** no session qualifies
- **THEN** the CLI SHALL print `No matching sessions lack '<match>' in their <scope>.`
- Source: (untested): `session_index/cli.py` `_cmd_audit_first_tool`

#### Scenario: Result limit
- **WHEN** more sessions qualify than `-n` allows
- **THEN** only the `-n` newest SHALL be listed
- Source: (untested): `session_index/search.py` `SessionSearch.first_tool_audit`

### Requirement: The audit window counts ordinary tool calls only
The audit SHALL count only `tool` events toward the `--within` window: subagent and skill calls SHALL NOT use up the window, and a session with no `tool` events SHALL never be listed.

#### Scenario: Agent and Skill calls first
- **WHEN** a session calls Agent, Skill, Read and then the matched tool
- **THEN** `--within 2` SHALL NOT list it and `--within 1` SHALL
- Source: `tests/test_session_events.py::test_audit_counts_only_kind_tool_rows`

#### Scenario: No tool calls
- **WHEN** a session makes no tool calls
- **THEN** the audit SHALL NOT list it at any window size
- Source: `tests/test_session_events.py::test_audit_lists_sessions_without_a_match_in_the_first_n_tool_calls`

### Requirement: --before-edit narrows the window to before the first edit
With `--before-edit`, the audit SHALL only count tool calls made before the session's first Edit, Write, MultiEdit or NotebookEdit call, and SHALL skip sessions that never edited.

#### Scenario: Edit before checking
- **WHEN** sessions edit then call the matched tool, call it then edit, never edit, and edit without calling it
- **THEN** `--before-edit` SHALL list the edit-first session and the edit-without-calling session, while the plain audit lists the never-edited session and the edit-without-calling session
- Source: `tests/test_session_events.py::test_audit_before_edit_only_counts_calls_before_the_first_edit`

### Requirement: The audit can be scoped to a project
`--project <name>` SHALL restrict the audit to sessions whose project name or folder contains the value, and `--project .` SHALL restrict it to the current folder's project.

#### Scenario: Project substring
- **WHEN** the user passes `--project demo`
- **THEN** only sessions whose project name or folder contains `demo` SHALL be considered
- Source: (untested): `session_index/search.py` `SessionSearch.first_tool_audit`

#### Scenario: Current folder
- **WHEN** the user passes `--project .`
- **THEN** the audit SHALL resolve the current folder's project identity and consider only that project's sessions
- Source: (untested): `session_index/cli.py` `_resolve_dot_project`, `_cmd_audit_first_tool`
