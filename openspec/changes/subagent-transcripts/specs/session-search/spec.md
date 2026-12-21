# Spec Delta

## ADDED Requirements

### Requirement: Search covers subagent transcripts
A search SHALL also match the text of indexed subagent transcripts (subagent-transcripts). A match in a child SHALL count as a match in its session: the session SHALL appear once, ranked by its best match across itself and its children. When that best match is in a child, its result card SHALL carry one more line naming the agent type, agent id and task.

#### Scenario: Subagent-only term found
- **WHEN** a term appears only in a child's reply
- **THEN** searching it SHALL return the parent session's card, with a line naming the child's type, id and task
- Source: `tests/test_search_subagents.py::test_child_only_term_found` (written in this change)

#### Scenario: One card per session
- **WHEN** a term appears in a session and in two of its children
- **THEN** the session SHALL be returned once
- Source: `tests/test_search_subagents.py::test_one_card_per_session` (written in this change)

#### Scenario: Many children don't crowd out other sessions
- **WHEN** one session's 60 children all match a term that 20 other sessions also match, and the limit is 20
- **THEN** the results SHALL hold 20 distinct sessions
- **AND** a search with `--include-automated` SHALL also return 20 distinct sessions
- Source: `tests/test_search_subagents.py::test_children_dont_crowd_out_sessions` (written in this change)
- Source: `tests/test_search_subagents.py::test_one_card_per_session` (written in this change)

### Requirement: Role filters and context for subagent hits
`--claude` SHALL match children's replies. `--mine` SHALL NOT match children at all, because a child's prompts are written by Claude, not the user. `--context` under a hit whose best match is in a child SHALL show exchanges from that child's transcript.

#### Scenario: --mine leaves children out
- **WHEN** a term appears only in a child's prompt
- **THEN** a plain search SHALL find it and `--mine` SHALL NOT
- Source: `tests/test_search_subagents.py::test_mine_excludes_children` (written in this change)

#### Scenario: Context from the child
- **WHEN** `--context` is given and a session's best match is in a child
- **THEN** the exchanges shown SHALL come from the child's transcript
- Source: `tests/test_search_subagents.py::test_context_reads_child_transcript` (written in this change)
