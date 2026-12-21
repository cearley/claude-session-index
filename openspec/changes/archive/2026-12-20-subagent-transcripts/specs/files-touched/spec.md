# Spec Delta

## ADDED Requirements

### Requirement: Files touched by subagents with --agents
`sessions files <path>`, `sessions files --session <ID>` and `sessions find --file <path>` SHALL list only sessions' own file touches by default. With `--agents`, `sessions files` SHALL also list each child's touches (subagent-transcripts) under its session, and `find --file` SHALL also match sessions whose children touched the path.

#### Scenario: A file only a child touched
- **WHEN** only a session's child edited `src/app.py`
- **THEN** `sessions files app.py` SHALL list nothing and `sessions files app.py --agents` SHALL list the session
- Source: `tests/test_cli_agents.py::test_files_agents_flag` (written in this change)
