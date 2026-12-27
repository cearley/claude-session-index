# Spec Delta

## MODIFIED Requirements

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

#### Scenario: Blocks and denials are tool errors
- **WHEN** a session has one hook-blocked result, one denied result, one failed `Bash` result and a Stop hook's block
- **THEN** the session SHALL have 3 tool errors, as before parser version 19 (the Stop block is not a tool result)
- Source: `tests/test_friction_signals.py::test_blocks_and_denials_count_as_tool_errors` (written in this change)
