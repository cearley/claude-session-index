# Spec Delta

## ADDED Requirements

### Requirement: Active time leaves subagents out
Active time in `sessions activity`, `sessions analytics` and every other time total SHALL count sessions' own transcripts only, never their subagent transcripts (subagent-transcripts), because a subagent's time overlaps its parent's.

#### Scenario: Child time not counted
- **WHEN** a session has 10 active minutes and its child 8, on the same day
- **THEN** `sessions activity` SHALL report 10 minutes for that day
- Source: `tests/test_subagents_not_sessions.py::test_child_time_not_counted` (written in this change)
