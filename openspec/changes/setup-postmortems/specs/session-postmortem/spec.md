# Spec Delta

## Purpose
Put everything the index knows about how one session's setup behaved on one page, `sessions postmortem <session>`, so a good session and a bad one can be compared section by section: skills, MCP calls, hooks, guardrail hits, friction, context footprint and compactions, for the session and its subagents.

## ADDED Requirements

### Requirement: Postmortem of one session
`sessions postmortem <session>` SHALL take a full session id or a unique prefix, as `sessions footprint` does, and SHALL print a header (id, title, project, environment, start time, active time, Claude Code version) followed by these sections in order: Skills, MCP, Hooks, Guardrails, Friction, Footprint, Compactions, Subagents. Each section SHALL count the session and its subagent transcripts together unless it says otherwise. An id that matches no session, or a prefix that matches more than one, SHALL be an error with exit status 1, and a child key SHALL be an error, as in `sessions agents`. The command SHALL open the database read-only and SHALL NOT migrate it; on a database without the hook tables it SHALL say to run `sessions index` first and exit with status 1.

#### Scenario: Sections in order
- **WHEN** `sessions postmortem` runs on a fixture session with a skill call, an MCP call, two hook runs, a hook block, a compaction and one subagent
- **THEN** it SHALL print the header and the eight section headings in order, each with that session's data
- Source: `tests/test_postmortem_cli.py::test_sections_in_order` (written in this change)

#### Scenario: Ambiguous prefix
- **WHEN** the prefix matches two sessions
- **THEN** the command SHALL print both ids and exit with status 1
- Source: `tests/test_postmortem_cli.py::test_ambiguous_prefix` (written in this change)

#### Scenario: Read-only
- **WHEN** `sessions postmortem` runs on a database at an older schema version
- **THEN** it SHALL say to run `sessions index` first and exit with status 1, and the schema version SHALL be unchanged
- Source: `tests/test_postmortem_cli.py::test_does_not_migrate` (written in this change)

### Requirement: Skills and MCP sections
The Skills section SHALL list each skill and slash command in order of first use, with its use count, the time of its first use, and, when the session's own footprint has `skill` pieces of that name, their bytes, once per skill used both by Claude and as a slash command. Skill bodies the transcript doesn't name SHALL be summed on a line of their own. The MCP section SHALL list each MCP server, grouped as `sessions footprint --by mcp` groups them, with its calls, failed calls (results that are `error`, `hook_block` or `denied` events), and its tools by calls.

#### Scenario: Skill order
- **WHEN** a session calls skill `b`, then runs `/a`, then calls skill `b` again
- **THEN** the Skills section SHALL list `b` (2 uses) before `/a` (1 use)
- Source: `tests/test_postmortem.py::test_skill_order` (written in this change)

#### Scenario: MCP by server
- **WHEN** a session calls `mcp__basic-memory__bm_search` twice, one failing, and `mcp__basic-memory__bm_read` once, denied by the classifier
- **THEN** the MCP section SHALL list server `basic-memory` with 3 calls, 2 failed, and its two tools
- Source: `tests/test_postmortem.py::test_mcp_by_server` (written in this change)

### Requirement: Hooks and guardrails sections
The Hooks section SHALL list each hook name with its runs per outcome, each hook event with the bytes of its `hook` footprint pieces, and then the runs with outcome `blocked`, `error` or `cancelled` by time, with their command when known and the first line of their message; runs with the same hook name, outcome, command and first line SHALL be one line, at the first one's time, with a count. The Guardrails section SHALL list every guardrail hit by time, marking a subagent's with its agent id, with its time, kind (hook block or denial), hook name or denial source, the blocking hook's command when known, tool (none for a Stop block), the first 100 characters of its message (without the `<HookEvent>:<Tool> hook error: [<command>]: ` it starts with), and what came next, followed by counts per kind and source, and then the count of other failed tool results by tool. A user's answers to `AskUserQuestion` and `ExitPlanMode`, which the transcript marks as failed, SHALL be counted apart from them.

#### Scenario: A block in order
- **WHEN** a session has a hook block from `PreToolUse:Bash` followed by an interrupt, and later a denial with source `classifier` on `Bash`
- **THEN** the Guardrails section SHALL list the block first, marked as followed by an interrupt, then the denial, and SHALL count 1 hook block and 1 `classifier` denial
- Source: `tests/test_postmortem.py::test_guardrails_in_order` (written in this change)

#### Scenario: Other failures counted apart
- **WHEN** a session has a hook block and two failed `Bash` results that are not hits
- **THEN** the Guardrails section SHALL count the block once and `Bash` with 2 other failures
- Source: `tests/test_postmortem.py::test_other_failures_counted_apart` (written in this change)

#### Scenario: Repeated hook errors
- **WHEN** a session has three `error` runs of `PostToolUse:Edit` by `lint.sh`, each with message `No such file`
- **THEN** the Hooks section SHALL list them on one line, at the first one's time, with count 3
- Source: `tests/test_postmortem.py::test_repeated_hook_errors_collapse` (written in this change)

### Requirement: Friction, footprint and compactions sections
The Friction section SHALL print the session's own stored interrupts, tool errors, AskUserQuestion calls and corrections; subagent counts are in the Subagents section. The Footprint and Compactions sections SHALL cover the session's own context only. The Footprint section SHALL print the context size at the last turn and at its peak, with the peak's turn number, the number of turns, and the three biggest piece groups by kind and name over the whole session with their bytes and estimated tokens, using `footprint_bytes_per_token`. The Compactions section SHALL list each compaction with its time and trigger, and the context size before and after it, saying so when only one of them is known.

#### Scenario: Peak and last
- **WHEN** a session's turns have context sizes 10000, 90000 and 30000
- **THEN** the Footprint section SHALL print last 30,000, peak 90,000 at turn 2, and 3 turns
- Source: `tests/test_postmortem.py::test_footprint_peak_and_last` (written in this change)

#### Scenario: Compaction sizes
- **WHEN** a session's context size drops from 150000 to 20000 across an `auto` compaction
- **THEN** the Compactions section SHALL list the compaction as `auto`, 150,000 → 20,000
- Source: `tests/test_postmortem.py::test_compaction_sizes` (written in this change)

### Requirement: Subagents section
The Subagents section SHALL list each subagent transcript under the agent that started it, as `sessions agents` nests them, with its agent type, description, and its own counts of hook runs, guardrail hits, other failed tool results, interrupts and tool errors, leaving out those that are zero. A session without subagents SHALL print `none`.

#### Scenario: Child counts
- **WHEN** a session has one child with one hook block and one failed `Read`
- **THEN** the Subagents section SHALL list the child with 1 guardrail hit and 1 other failure
- Source: `tests/test_postmortem.py::test_child_counts` (written in this change)

### Requirement: Sections say what wasn't recorded
A section whose data the session's Claude Code version didn't record SHALL say so in one line instead of showing empty or zero counts as fact. A session indexed before parser version 19 SHALL get a note in the Hooks, Guardrails and Subagents sections that they need a re-index, a session with no event log at all SHALL say so in the Skills, MCP and Compactions sections; and its subagents' hook runs, guardrail hits and other failures SHALL be left out. When the session's version is older than 2.1.322, the Guardrails section SHALL note that denial sources come from result text only. When the session's footprint has no request shapes, the Footprint section SHALL print the note `sessions footprint` prints for that case.

#### Scenario: Older version
- **WHEN** `sessions postmortem` runs on a session recorded by Claude Code 2.1.140, whose footprint has no request shapes
- **THEN** the Guardrails and Footprint sections SHALL each print their note
- Source: `tests/test_postmortem.py::test_older_version_notes` (written in this change)

#### Scenario: Indexed before hook activity
- **WHEN** `sessions postmortem` runs on a session with a subagent, last indexed at parser version 18
- **THEN** the Hooks, Guardrails and Subagents sections SHALL each print the note, and the subagent's line SHALL have no hook runs, guardrail hits or other failures
- Source: `tests/test_postmortem.py::test_stale_session_says_so` (written in this change)

#### Scenario: No footprint
- **WHEN** a session has no turns
- **THEN** the Footprint section SHALL say no footprint is recorded, not print zero sizes
- Source: `tests/test_postmortem.py::test_no_footprint` (written in this change)
