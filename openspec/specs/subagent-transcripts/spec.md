# subagent-transcripts Specification

## Purpose

Index the transcripts of the subagents a session starts as children of that session: which files count, how each child links to its parent session and parent agent, what a child row records, and the `sessions agents` tree that shows them.

## Requirements

### Requirement: Which subagent transcripts are indexed
The system SHALL index every file named `agent-<agent-id>.jsonl` in a `<session-id>/subagents/` folder beside a session's transcript, in every configured projects directory, as a child of session `<session-id>`. It SHALL skip harness agents, whose agent id starts with `aprompt_suggestion-`, `acompact-` or `aside_question-`. Other files in that folder, and files deeper under it, SHALL NOT be indexed.

#### Scenario: Child found beside its session
- **WHEN** a projects directory holds `p/S.jsonl` and `p/S/subagents/agent-a1b2c3.jsonl`
- **THEN** an index pass SHALL index the latter as child `a1b2c3` of session `S`
- Source: `tests/test_subagents.py::test_child_indexed_with_session` (written in this change)

#### Scenario: Harness agents skipped
- **WHEN** the folder also holds `agent-aprompt_suggestion-ff01.jsonl`, `agent-acompact-ff02.jsonl` and `agent-aside_question-ff03.jsonl`
- **THEN** none of them SHALL be indexed or counted anywhere
- Source: `tests/test_subagents.py::test_harness_agents_skipped` (written in this change)

#### Scenario: Other files ignored
- **WHEN** the folder holds `agent-a1.meta.json`, `agent-a1.forked-skill.json` and `model-calls/calls.jsonl.record`
- **THEN** none of them SHALL be indexed as a child
- Source: `tests/test_subagents.py::test_only_agent_jsonl_files_are_children` (written in this change)

### Requirement: Children only of indexed sessions
A child SHALL be indexed only when its session is indexed, so a `subagents/` folder whose session transcript is gone and was never indexed SHALL NOT be indexed.

#### Scenario: Orphan folder skipped
- **WHEN** a projects directory holds `p/S/subagents/agent-a1.jsonl` but no `p/S.jsonl`, and `S` was never indexed
- **THEN** nothing SHALL be indexed for it
- Source: `tests/test_subagents.py::test_orphan_folder_skipped` (written in this change)

### Requirement: How a child links to its parent
A child's agent type and task description SHALL come from its `agent-<agent-id>.meta.json` when that file has them, and otherwise from the parent transcript's `Agent` call, or `Skill` call for a forked skill (type `skill:<name>`), whose result names the agent id. A child with no metadata and no matching parent call SHALL still be indexed, with no type or description.

#### Scenario: Metadata gives type and task
- **WHEN** a child's metadata has `agentType` `Explore` and `description` `Find the parser`
- **THEN** its row SHALL record that type and description
- Source: `tests/test_subagent_shape.py::test_meta_gives_type_and_task` (written in this change)

#### Scenario: Forked skill linked through the parent
- **WHEN** a child has no metadata and the parent's `Skill` call for `review` has a result whose `agentId` is the child's id
- **THEN** the child's row SHALL record type `skill:review`
- Source: `tests/test_subagent_shape.py::test_skill_call_links_fork` (written in this change)

#### Scenario: Older child linked through the parent
- **WHEN** a child has no metadata file and the parent's `Agent` call with `subagent_type` `general-purpose` has a result whose `agentId` is the child's id
- **THEN** the child's row SHALL record type `general-purpose` and that call's description
- Source: `tests/test_subagent_shape.py::test_parent_call_gives_type_without_meta` (written in this change)

#### Scenario: Unlinked child kept
- **WHEN** a child has no metadata and no parent call names it
- **THEN** it SHALL be indexed with no type and no description
- Source: `tests/test_subagent_shape.py::test_unlinked_child_indexed` (written in this change)

### Requirement: Nested agents and teams
The agent that started a nested child SHALL come from its metadata's `parentAgentId`, and a child without one SHALL be a direct child of its session. A team name SHALL come from the metadata's `teamName`.

#### Scenario: Nested child
- **WHEN** a child's metadata has `parentAgentId` naming another child of the same session
- **THEN** the child SHALL be recorded under that agent
- Source: `tests/test_subagents.py::test_nested_child_recorded_under_its_agent` (written in this change)

### Requirement: What a child row records
Each indexed child SHALL record its parent session, agent id, parent agent, agent type, team name, task description, the text of its first `user` entry (not necessarily its first entry) cut to 300 characters, its first and last entry times, active minutes (measured as for a session), interrupts, tool errors and AskUserQuestion calls. It SHALL also record, under its own key and not its parent's, the tools, skills, models and tokens, files touched, events and search text that a session records.

#### Scenario: Child facts kept apart from the parent
- **WHEN** a session calls Read once and its child calls Read three times
- **THEN** the session's own Read count SHALL be 1 and the child's 3
- Source: `tests/test_subagents.py::test_child_facts_kept_apart` (written in this change)

#### Scenario: Prompt cut
- **WHEN** a child's first user entry is 1,000 characters long
- **THEN** its recorded prompt SHALL be its first 300 characters
- Source: `tests/test_subagent_shape.py::test_prompt_cut_to_300` (written in this change)

### Requirement: How a child ended
Each child SHALL record how it ended: `stopped` when its metadata says `stoppedByUser`, otherwise `failed` when the parent's matching tool result is an error, otherwise `finished` when its metadata says `finished` or that tool result reports the agent's work (not only its launch), and otherwise `not observed`. A child whose file can't be read and that has no earlier row SHALL be recorded as `unreadable`, with no facts.

#### Scenario: How it ended
- **WHEN** one child's metadata says finished, one child's parent tool result is an error, and one child has neither metadata nor a result
- **THEN** they SHALL record `finished`, `failed` and `not observed`
- Source: `tests/test_subagent_shape.py::test_how_it_ended` (written in this change)

#### Scenario: A launch is not an ending
- **WHEN** a child's parent tool result has status `async_launched` or `teammate_spawned` and its metadata doesn't say finished
- **THEN** it SHALL record `not observed`
- Source: `tests/test_subagent_shape.py::test_launch_only_is_not_observed` (written in this change)

#### Scenario: Stopped by the user
- **WHEN** a child's metadata has `stoppedByUser` true
- **THEN** it SHALL record `stopped`
- Source: `tests/test_subagent_shape.py::test_stopped_by_user` (written in this change)

#### Scenario: Unreadable child
- **WHEN** a new child file can't be read
- **THEN** the pass SHALL count an error, record the child as `unreadable`, and not count it again until the file changes
- Source: `tests/test_subagents.py::test_unreadable_child` (written in this change)

### Requirement: Children follow their session's re-parse
A session's children SHALL be re-parsed whenever the session is, and the session and all its children SHALL be re-parsed when any child file is new or has changed since its last parse. A child whose file is gone SHALL keep its row, unless its session is rebuilt from an archive copy that holds the child's file, which SHALL rebuild the child from that copy too. Children SHALL be indexed by an index pass, `sessions index --session`, the SessionEnd hook's re-index, and a rebuild from the archive.

#### Scenario: New child re-parses its session
- **WHEN** a session is unchanged but a new child file has appeared since the last pass
- **THEN** the next pass SHALL index the new child and re-parse the session
- Source: `tests/test_subagents.py::test_new_child_reparses_session` (written in this change)

#### Scenario: Gone child kept
- **WHEN** a child's file is deleted and its session is re-parsed
- **THEN** the child's row and facts SHALL remain
- Source: `tests/test_subagents.py::test_gone_child_kept` (written in this change)

#### Scenario: Child rebuilt from the archive
- **WHEN** a session with one child has been archived and both source files are deleted, and the parser version is bumped
- **THEN** the next pass SHALL rebuild both rows from their archive copies
- Source: `tests/test_subagents.py::test_child_rebuilt_from_archive` (written in this change)

#### Scenario: Hook re-index includes children
- **WHEN** the SessionEnd hook re-indexes a session that has a child
- **THEN** the child SHALL be indexed
- Source: `tests/test_subagents.py::test_hook_reindex_indexes_children` (written in this change)

### Requirement: Children are not sessions
A child SHALL NOT count as a session: not in `stats`, `recent`, `find`, `resume`, `topics`, `context`, session-id prefix lookup, or any session count. A session id or prefix SHALL never resolve to a child.

#### Scenario: Session counts unchanged
- **WHEN** the fixture set is indexed with and without its child files
- **THEN** `sessions stats`, `sessions recent` and `sessions find` SHALL print the same output
- Source: `tests/test_subagents_not_sessions.py::test_children_are_not_sessions` (written in this change)

### Requirement: The agents tree
`sessions agents <session>` SHALL take a full session id or a prefix (resolved as in session-search) and print the session's title and id, then one line per child, nested under the agent that started it and ordered by first entry time. Each line SHALL show the agent type (or `?`), team name if any, task description (else the prompt), tool calls, active minutes, total tokens (input, output, cache write and cache read) and how it ended, `not observed` printed as `completion not observed`.

#### Scenario: Tree printed
- **WHEN** a session has two children, one of which started a third
- **THEN** `sessions agents <id>` SHALL print three lines, the third indented under its starter, each with type, task, tool calls, active minutes, tokens and ending
- Source: `tests/test_cli_agents.py::test_agents_tree` (written in this change)

#### Scenario: Completion not observed
- **WHEN** a child's ending is `not observed`
- **THEN** its line SHALL say `completion not observed`
- Source: `tests/test_cli_agents.py::test_completion_not_observed` (written in this change)

### Requirement: The agents tree's empty and unknown cases
`sessions agents` for a session with no children SHALL print `No subagents indexed for this session.`, and for an id that isn't an indexed session (including a child key or an unknown full-length id) SHALL print an error to stderr and exit non-zero.

#### Scenario: Unknown id
- **WHEN** the id matches no session
- **THEN** it SHALL exit non-zero with an error on stderr
- Source: `tests/test_cli_agents.py::test_unknown_session` (written in this change)

#### Scenario: No children
- **WHEN** the session has no children
- **THEN** it SHALL print `No subagents indexed for this session.`
- Source: `tests/test_cli_agents.py::test_no_children` (written in this change)

### Requirement: Tool and skill totals with --agents
`sessions tools` and `sessions skills` SHALL count only sessions' own calls by default. With `--agents` they SHALL also count the calls of every child, attributed to its session.

#### Scenario: Tools with and without children
- **WHEN** a session calls Read once and its child calls Read three times
- **THEN** `sessions tools` SHALL count 1 Read and `sessions tools --agents` 4
- Source: `tests/test_cli_agents.py::test_tools_agents_flag` (written in this change)
