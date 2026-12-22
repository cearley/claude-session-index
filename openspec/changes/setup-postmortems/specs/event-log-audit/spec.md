# Spec Delta

## MODIFIED Requirements

### Requirement: Transcript entries become ordered events
The system SHALL record, for each indexed session, an ordered log of events of ten kinds: a real user prompt (`user`), a slash command (`slash`), an interrupt marker (`interrupt`), an ordinary tool call (`tool`), a subagent call (`agent`), a skill call (`skill`), a compaction (`compact`), a failure (`error`), a hook block (`hook_block`) and a permission denial (`denied`). A failed tool result that is a guardrail hit (`hook-activity`) SHALL be a `hook_block` event (named by the hook name) or a `denied` event (named by the tool) instead of an `error` event, with the result text as detail. A Stop hook's block is not a tool result and SHALL NOT be an event. Field meanings are defined in `docs/DOMAIN.md` (Ordered event log).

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
- **WHEN** a tool result is marked as an error and is not a guardrail hit, or Claude's reply is an API-error placeholder
- **THEN** the log SHALL contain an `error` event named by the failing tool (or `api_error`) with the error text as detail
- Source: `tests/test_session_events.py::test_failed_tool_result_and_api_error_are_error_events`

#### Scenario: Hook block
- **WHEN** a `Bash` result is an error whose text starts `PreToolUse:Bash hook error: `
- **THEN** the log SHALL contain a `hook_block` event named `PreToolUse:Bash` with the text as detail, and no `error` event for that result
- Source: `tests/test_session_events.py::test_hook_blocked_result_is_a_hook_block_event` (written in this change)

#### Scenario: Hook block from an attachment
- **WHEN** a `hook_blocking_error` attachment with hook name `PreToolUse:Read` is followed by a failed `Read` result for the same call
- **THEN** the log SHALL contain one `hook_block` event named `PreToolUse:Read` at the result's place, and no event for the attachment
- Source: `tests/test_session_events.py::test_attachment_block_is_one_hook_block_event` (written in this change)

#### Scenario: Stop block
- **WHEN** a transcript has a Stop hook's `hook_blocking_error` attachment
- **THEN** the log SHALL contain no event for it
- Source: `tests/test_session_events.py::test_stop_block_is_not_an_event` (written in this change)

#### Scenario: Denial
- **WHEN** an `Edit` result is an error whose entry's `permissionDecision` is a `reject` with source `user_reject`
- **THEN** the log SHALL contain a `denied` event named `Edit` with the result text as detail, and no `error` event for that result
- Source: `tests/test_session_events.py::test_user_rejection_is_a_denied_event` (written in this change)
