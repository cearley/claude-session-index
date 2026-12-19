# Spec Delta

## ADDED Requirements

### Requirement: Unusable hook input never fails the user's turn
The hook SHALL exit 0, with no output, when its stdin payload isn't a JSON object: not JSON at all, empty, or valid JSON of another type. Fields of the wrong type SHALL be ignored, as though they were missing. A state file that can't be read, isn't valid JSON, or holds valid JSON that isn't an object SHALL be treated as empty. Interrupts (`KeyboardInterrupt`, `SystemExit`) raised while the hook reads its input SHALL still propagate.

#### Scenario: Malformed payload
- **WHEN** the hook runs, for any event, with a stdin payload that is not JSON, is empty, is a JSON array, number, string or `null`, or carries a `session_id` that isn't a string
- **THEN** it SHALL exit 0 with nothing on stderr and SHALL not create the database
- Source: `tests/test_topic_capture_errors.py::test_hook_exits_zero_on_malformed_payload`

#### Scenario: Corrupt or unreadable state file
- **WHEN** the state file isn't valid JSON, or reading it raises an `OSError`
- **THEN** the hook SHALL treat the state as empty
- Source: `tests/test_topic_capture_errors.py::test_corrupt_state_file_reads_as_empty`, `tests/test_topic_capture_errors.py::test_unreadable_state_file_reads_as_empty`

#### Scenario: State file that isn't a JSON object
- **WHEN** the state file holds valid JSON that isn't an object, such as `[]`, or checking whether it exists raises an `OSError`
- **THEN** the hook SHALL treat the state as empty
- Source: `tests/test_topic_capture_errors.py::test_non_object_state_file_reads_as_empty` (written in this change)

#### Scenario: Interrupt while reading state
- **WHEN** reading the state file raises `KeyboardInterrupt` or `SystemExit`
- **THEN** that exception SHALL propagate
- Source: `tests/test_topic_capture_errors.py::test_state_read_does_not_swallow_interrupts`
