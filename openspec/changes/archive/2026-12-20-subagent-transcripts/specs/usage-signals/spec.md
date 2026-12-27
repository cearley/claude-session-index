# Spec Delta

## ADDED Requirements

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
