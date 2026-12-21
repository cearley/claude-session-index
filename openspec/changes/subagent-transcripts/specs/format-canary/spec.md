# Spec Delta

## ADDED Requirements

### Requirement: Subagent transcripts are observed
Each parse of an indexed subagent transcript (subagent-transcripts) SHALL record its format values as a session's parse does, with the child as the sample. A child sample SHALL be shown as its session's short id and its agent id, with a hint to run `sessions agents` on that session. The known list SHALL include the values the subagent transcripts on this machine held when this change was made, so that only later values are reported. The coverage line SHALL keep counting sessions only.

#### Scenario: Child values recorded
- **WHEN** a child transcript holds an entry type no session transcript holds
- **THEN** `sessions doctor format` SHALL list it, with the sample shown as `<session prefix>/<agent id>`
- Source: `tests/test_format_canary.py::test_child_values_recorded` (written in this change)
