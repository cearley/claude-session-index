# context-footprint Specification

## Purpose

Show what filled a session's context: its context size at every API call, from the transcript's own usage, and the pieces the model was sent (system prompt, tool definitions, prompts, tool results, skill bodies, reminders, hook output, compaction summaries, its own earlier output), measured in bytes and estimated in tokens, for one session (`sessions footprint <session>`) and across sessions (`sessions footprint --by`).

## Requirements

### Requirement: Turns and context size
On each parse the system SHALL record one turn per distinct assistant message id in the transcript, numbered 1, 2, … in transcript order, with its time, model, and input, cache-read, cache-creation and output tokens from the message's `usage`. A message's repeated streamed entries SHALL count once. An assistant message with no `usage`, or whose model is `<synthetic>`, SHALL NOT be a turn. A turn's context size SHALL be its input plus cache-read plus cache-creation tokens.

#### Scenario: Context size from usage
- **WHEN** a transcript's second assistant message has `usage` input 10, cache-read 40000 and cache-creation 2500
- **THEN** turn 2 SHALL record those values and a context size of 42510
- Source: `tests/test_footprint_shape.py::test_context_size_from_usage` (written in this change)

#### Scenario: Streamed chunks count once
- **WHEN** three assistant entries share one message id
- **THEN** they SHALL make one turn
- Source: `tests/test_footprint_shape.py::test_streamed_chunks_one_turn` (written in this change)

#### Scenario: Synthetic messages are not turns
- **WHEN** an assistant entry has model `<synthetic>`
- **THEN** it SHALL NOT be a turn, and the turns around it SHALL be numbered without a gap
- Source: `tests/test_footprint_shape.py::test_synthetic_not_a_turn` (written in this change)

### Requirement: Footprint pieces and the turn they go into
On each parse the system SHALL record one footprint piece for each thing the model was sent, with its kind, a name (or none), its size in bytes, and the turn it first went into. A piece after the transcript's last turn SHALL NOT be recorded, because no request sent it. Bytes SHALL be the UTF-8 length of the raw transcript text the piece stands for, measured before any cleaning of search text, so wrappers such as `<system-reminder>` count.

#### Scenario: Nothing after the last turn
- **WHEN** a transcript ends with a user prompt that no assistant message answered
- **THEN** no piece SHALL be recorded for that prompt
- Source: `tests/test_footprint_shape.py::test_nothing_after_last_turn` (written in this change)

### Requirement: Which turn a piece goes into
Where the transcript records requests, a piece SHALL go into the first turn after the first `api-request` entry after it, so a piece logged between a request and its response goes into the following turn, and a piece before a request that got no response (a retry or an error) goes into the next turn that did. Where it records none, a piece SHALL go into the first turn after it in transcript order.

#### Scenario: A tool result goes into the next turn
- **WHEN** turn 3's assistant message calls `Read`, and its result is followed by turn 4
- **THEN** a `tool_result` piece named `Read`, with the result's bytes, SHALL be recorded at turn 4
- Source: `tests/test_footprint_shape.py::test_tool_result_goes_into_next_turn` (written in this change)

#### Scenario: Logged after the request, sent with the next one
- **WHEN** a `total_tokens_reminder` attachment with a `rendered` value is logged after turn 3's `api-request` entry and before turn 3's assistant message
- **THEN** its piece SHALL be recorded at turn 4
- Source: `tests/test_footprint_shape.py::test_piece_after_request_goes_to_next_turn` (written in this change)

#### Scenario: A request with no response
- **WHEN** a tool result is followed by an `api-request` entry that gets no assistant message, then another `api-request` and turn 6
- **THEN** the tool result's piece SHALL be recorded at turn 6
- Source: `tests/test_footprint_shape.py::test_unanswered_request_keeps_pieces` (written in this change)

### Requirement: Kinds of conversation pieces
The system SHALL record a real user prompt, a slash command or an interrupt marker as kind `prompt`, a compaction summary as `compaction`, and the text and tool calls of one assistant message as `assistant`, each with no name.

#### Scenario: Assistant output goes into the next turn
- **WHEN** turn 5's assistant message has 2,000 bytes of text and tool calls and is followed by turn 6
- **THEN** an `assistant` piece of 2,000 bytes SHALL be recorded at turn 6
- Source: `tests/test_footprint_shape.py::test_assistant_output_next_turn` (written in this change)

#### Scenario: Compaction summary
- **WHEN** a user entry is a compaction summary
- **THEN** its piece SHALL be kind `compaction`, not `prompt`
- Source: `tests/test_footprint_shape.py::test_compaction_summary_kind` (written in this change)

### Requirement: Kinds of tool results
The system SHALL record a tool result as kind `mcp_result` when the tool whose call it answers has a name starting `mcp__`, and as `tool_result` otherwise, named by that tool.

#### Scenario: MCP result
- **WHEN** a tool result answers a call to `mcp__basic-memory__bm_search`
- **THEN** its piece SHALL be kind `mcp_result` named `mcp__basic-memory__bm_search`
- Source: `tests/test_footprint_shape.py::test_mcp_result_kind` (written in this change)

### Requirement: Kinds of meta user entries
A user entry marked `isMeta` SHALL be classified by its fields before its text, in this order: a compaction summary (`isCompactSummary`) as `compaction`; hook feedback (`hookText`, `hookKinds` or `hookFeedback`) as `hook`; a skill body (`invokedSkill` or `sourceToolUseID`) as `skill`, named by `invokedSkill` or by the skill of the `Skill` call `sourceToolUseID` names; a message from another session (`origin`) as `other`. A meta entry with none of these SHALL be classified by its text.

#### Scenario: Skill body without the usual prefix
- **WHEN** a meta user entry with `sourceToolUseID` pointing at a `Skill` call for `opsx:propose` starts `Propose a new change`
- **THEN** its piece SHALL be kind `skill` named `opsx:propose`, not `prompt`
- Source: `tests/test_footprint_shape.py::test_skill_body_by_source_tool_use` (written in this change)

#### Scenario: Hook feedback
- **WHEN** a meta user entry has `hookText` and starts `Stop hook feedback:`
- **THEN** its piece SHALL be kind `hook`
- Source: `tests/test_footprint_shape.py::test_hook_feedback_kind` (written in this change)

#### Scenario: Message from another session
- **WHEN** a meta user entry has `origin` and starts `Another Claude session sent a message`
- **THEN** its piece SHALL be kind `other`, not `prompt`
- Source: `tests/test_footprint_shape.py::test_peer_message_is_other` (written in this change)

### Requirement: Kinds of injected context
The system SHALL record an injected skill body as kind `skill`, named by the skill when the transcript names it. A rendered attachment SHALL be kind `hook`, named by its hook event, when its attachment type starts `hook_`, and otherwise kind `reminder`, named by its attachment type. Hook feedback text SHALL be kind `hook`. Any other harness text (local-command output, task notifications, messages from other sessions) SHALL be kind `other`, with no name.

#### Scenario: Rendered attachment
- **WHEN** an attachment of type `skill_listing` has a `rendered` value of 9,000 bytes
- **THEN** a `reminder` piece named `skill_listing` with 9,000 bytes SHALL be recorded
- Source: `tests/test_footprint_shape.py::test_rendered_attachment_is_reminder` (written in this change)

#### Scenario: Hook attachment
- **WHEN** an attachment of type `hook_additional_context` with hook event `SessionStart` has a `rendered` value
- **THEN** its piece SHALL be kind `hook` named `SessionStart`
- Source: `tests/test_footprint_shape.py::test_hook_attachment_kind` (written in this change)

#### Scenario: Skill body
- **WHEN** a meta user entry with `invokedSkill` `opsx:propose` holds its body
- **THEN** its piece SHALL be kind `skill` named `opsx:propose`
- Source: `tests/test_footprint_shape.py::test_skill_body_kind` (written in this change)

### Requirement: Inline reminders and what isn't measured
A `<system-reminder>` block inside user or tool-result text SHALL be its own `reminder` piece named `inline`, and the text around it SHALL keep its own kind. Thinking blocks, images and `document` blocks SHALL NOT be measured. Attachments without a `rendered` value SHALL NOT be measured, because the model isn't sent them.

#### Scenario: Inline reminder split out
- **WHEN** a tool result's text is 1,000 bytes of output followed by a 300-byte `<system-reminder>` block
- **THEN** a `tool_result` piece of 1,000 bytes and a `reminder` piece named `inline` of 300 bytes SHALL be recorded
- Source: `tests/test_footprint_shape.py::test_inline_reminder_split_out` (written in this change)

#### Scenario: Unrendered attachments skipped
- **WHEN** a `hook_success` attachment has no `rendered` value
- **THEN** no piece SHALL be recorded for it
- Source: `tests/test_footprint_shape.py::test_unrendered_attachment_skipped` (written in this change)

#### Scenario: Thinking adds nothing
- **WHEN** an assistant message has a thinking block with a 5,000-byte signature and 200 bytes of text
- **THEN** its `assistant` piece SHALL be 200 bytes
- Source: `tests/test_footprint_shape.py::test_thinking_not_measured` (written in this change)

### Requirement: Fixed overhead from request shapes
When a transcript records request shapes, the system SHALL record, at the first turn whose request used a shape (a turn's request being the last `api-request` entry, of any query source, since the previous turn), a `system` piece for its system prompt and one `tool_def` piece per tool, named by the tool.

#### Scenario: Shape at the first turn
- **WHEN** turn 1's request uses a shape with a 7,000-byte system prompt and 13 tools
- **THEN** turn 1 SHALL have one `system` piece of 7,000 bytes and 13 `tool_def` pieces
- Source: `tests/test_footprint_shape.py::test_shape_at_first_turn` (written in this change)

### Requirement: Changes of request shape
A turn whose shape differs from that of the last turn whose shape is known SHALL get a `tool_def` piece only for each tool that is new or whose definition changed, and a `system` piece only when the system prompt changed. Removed tools SHALL add no piece.

#### Scenario: Only the change of a later shape
- **WHEN** turn 4's request uses a shape that adds two MCP tools to turn 3's and keeps the same system prompt
- **THEN** turn 4 SHALL get exactly two `tool_def` pieces, named by those tools
- Source: `tests/test_footprint_shape.py::test_later_shape_adds_only_changes` (written in this change)

### Requirement: Token estimate
The system SHALL estimate a piece's tokens as its bytes divided by config `footprint_bytes_per_token` (a number greater than 0, default 2.5), and SHALL label every estimated column as an estimate. A group's or a turn's estimate SHALL be its total bytes divided by the ratio, rounded once to the nearest whole token, not a sum of rounded pieces. A value that isn't a number greater than 0 SHALL be ignored with a warning, as for any wrongly typed key, and the default used.

#### Scenario: Default ratio
- **WHEN** no config sets `footprint_bytes_per_token` and a piece has 5,000 bytes
- **THEN** its estimate SHALL be 2,000 tokens
- Source: `tests/test_footprint.py::test_default_ratio` (written in this change)

#### Scenario: Bad ratio ignored
- **WHEN** config sets `footprint_bytes_per_token` to 0
- **THEN** `sessions` SHALL print one warning naming the key and use 2.5
- Source: `tests/test_config_records.py::test_bad_footprint_ratio_ignored` (written in this change)

### Requirement: Unexplained growth
A turn's unexplained growth SHALL be its context size minus the previous turn's (for turn 1, minus zero) minus the estimated tokens of the pieces recorded at that turn, and SHALL be labeled as an estimate. On a turn whose context size dropped it SHALL be left blank, because the drop isn't growth.

#### Scenario: Growth the pieces don't explain
- **WHEN** turn 7's context is 1,000 tokens larger than turn 6's and its pieces total 1,500 bytes at the default ratio
- **THEN** turn 7's unexplained growth SHALL be 400 tokens
- Source: `tests/test_footprint.py::test_unexplained_growth` (written in this change)

#### Scenario: Blank after a drop
- **WHEN** turn 9's context is smaller than turn 8's
- **THEN** turn 9's unexplained growth SHALL be blank
- Source: `tests/test_footprint.py::test_unexplained_blank_on_drop` (written in this change)

### Requirement: Footprint of one session
`sessions footprint <session>` SHALL take a full session id or a prefix (resolved as in session-search) and print:
- a header: title, id, the ratio in use, and a note that tokens other than context size are estimates;
- a summary: turns, peak and final context size, compactions;
- per listed turn: number, time, context size, growth, unexplained growth, and its largest piece;
- the top pieces by kind and name (count, bytes, estimated tokens) for each segment.

#### Scenario: Large tool result is the top contributor
- **WHEN** a fixture session's largest piece is one 200 KB `Bash` tool result
- **THEN** `sessions footprint <id>` SHALL show `tool_result Bash` first in the top pieces and as the largest piece of the turn it went into
- Source: `tests/test_footprint_cli.py::test_large_tool_result_is_top` (written in this change)

#### Scenario: Context sizes match usage
- **WHEN** `sessions footprint <id> --all` runs on a fixture session
- **THEN** every turn's context size SHALL equal its transcript usage's input plus cache-read plus cache-creation tokens
- Source: `tests/test_footprint_cli.py::test_context_sizes_match_usage` (written in this change)

#### Scenario: Top pieces per segment
- **WHEN** a session compacts once, with a large `Read` result before the compaction and a large `Bash` result after it
- **THEN** the first segment's top pieces SHALL show `Read` and the second's `Bash`
- Source: `tests/test_footprint_cli.py::test_top_pieces_per_segment` (written in this change)

### Requirement: Which turns and pieces are listed
A turn whose context size dropped SHALL start a new segment, which it belongs to, so each compaction (and its summary) starts a new one. By default `sessions footprint <session>` SHALL list the 20 turns with the largest growth and every turn whose context size dropped, in turn order, and say how many turns it left out. `--all` SHALL list every turn. `--top N` (N ≥ 1, default 10 here) SHALL set how many grouped pieces each segment shows.

#### Scenario: Compaction shown
- **WHEN** a session's context drops from 150,000 to 30,000 tokens after a compaction
- **THEN** that turn SHALL be listed with its negative growth, even when 20 other turns grew more
- Source: `tests/test_footprint_cli.py::test_compaction_turn_listed` (written in this change)

### Requirement: Transcripts without request shapes
For a session with turns but no `system` or `tool_def` piece, `sessions footprint` SHALL print a line saying the transcript records no request shapes, so the system prompt and tool definitions (and, before rendered attachments, the attachments) aren't measured and show as unexplained growth.

#### Scenario: Transcript without shapes
- **WHEN** a session's transcript has usage but no `api-request-shape` entries
- **THEN** `sessions footprint` SHALL print its turns and the note about unmeasured overhead
- Source: `tests/test_footprint_cli.py::test_no_shapes_note` (written in this change)

### Requirement: Sessions with no footprint
For a session with no turns, `sessions footprint` SHALL print `No footprint recorded for this session.`, and for an id that isn't an indexed session (including a subagent's child key) it SHALL print an error and exit non-zero. It SHALL NOT change the database's schema.

#### Scenario: Unknown id
- **WHEN** `sessions footprint` is given a child key or an id that matches no session
- **THEN** it SHALL print an error and exit non-zero
- Source: `tests/test_footprint_cli.py::test_unknown_id_errors` (written in this change)

#### Scenario: Database without footprint tables
- **WHEN** the database predates the footprint tables
- **THEN** `sessions footprint <id>` SHALL print `No footprint recorded for this session.` and leave the schema version unchanged
- Source: `tests/test_footprint_cli.py::test_old_schema_reads_as_empty` (written in this change)

### Requirement: Footprint across sessions
`sessions footprint --by <kind|tool|mcp|skill|reminder|hook|tool_def>` SHALL rank pieces across sessions, largest total bytes first: one row per group with its total bytes, estimated tokens, piece count and number of sessions. `kind` SHALL group by kind; `tool` SHALL group `tool_result` and `mcp_result` pieces by tool; `mcp` SHALL group `mcp_result` pieces by server (the part between `mcp__` and the next `__`); the others SHALL group that kind's pieces by name.

#### Scenario: Rank tools across sessions
- **WHEN** two sessions have `Bash` results of 50 KB and 30 KB and one `Read` result of 60 KB
- **THEN** `sessions footprint --by tool` SHALL list `Bash` (80 KB, 2 pieces, 2 sessions) before `Read`
- Source: `tests/test_footprint_cli.py::test_by_tool_ranks` (written in this change)

#### Scenario: MCP grouped by server
- **WHEN** results come from `mcp__basic-memory__bm_search` and `mcp__basic-memory__bm_read`
- **THEN** `sessions footprint --by mcp` SHALL show one row, `basic-memory`, with their sum
- Source: `tests/test_footprint_cli.py::test_by_mcp_groups_server` (written in this change)

### Requirement: Filters for footprint across sessions
`sessions footprint --by` SHALL accept one of `--week`, `--month` or `--days N`, keeping sessions active in that window, and SHALL leave out automated sessions unless given `--include-automated`, both as `sessions cost` does. `--top N` (N ≥ 1, default 20 here) SHALL set how many rows are shown.

#### Scenario: Window keeps recent sessions
- **WHEN** one session was last active 3 days ago and another 40 days ago
- **THEN** `sessions footprint --by kind --month` SHALL count only the first
- Source: `tests/test_footprint_cli.py::test_by_window` (written in this change)

### Requirement: Subagent footprints
A subagent transcript indexed as a child SHALL get turns and pieces under its child key, by the same rules. `sessions footprint --by` SHALL count only sessions' own transcripts by default, and with `--agents` SHALL also count every child's pieces, attributed to its session for the session count, the window and the automated filter.

#### Scenario: Children only with --agents
- **WHEN** a session's child has a 40 KB `Grep` result and the session has none
- **THEN** `sessions footprint --by tool` SHALL NOT list `Grep`, and with `--agents` it SHALL list `Grep` in 1 session
- Source: `tests/test_footprint_cli.py::test_by_agents_adds_children` (written in this change)

### Requirement: The two forms of footprint
`sessions footprint` SHALL take exactly one of a session or `--by`, and SHALL print an error and exit non-zero when given both or neither. `--all` SHALL be accepted only with a session, and `--week`, `--month`, `--days`, `--include-automated` and `--agents` only with `--by`; any other combination SHALL be an error.

#### Scenario: Both forms at once
- **WHEN** `sessions footprint abc123 --by tool` runs
- **THEN** it SHALL print an error and exit non-zero
- Source: `tests/test_footprint_cli.py::test_session_and_by_exclusive` (written in this change)

#### Scenario: A --by flag on the session form
- **WHEN** `sessions footprint abc123 --week` runs
- **THEN** it SHALL print an error and exit non-zero
- Source: `tests/test_footprint_cli.py::test_session_form_rejects_by_flags` (written in this change)

### Requirement: Pieces count when added
Both forms of `sessions footprint` SHALL count a piece once, at the turn it was added, though the model is sent it again on every later turn until a compaction drops it, and SHALL say so in their output, so that overhead sent with every request isn't read as small.

#### Scenario: The note is printed
- **WHEN** `sessions footprint <id>` or `sessions footprint --by kind` runs on a session with pieces
- **THEN** its output SHALL include the note that pieces count once, when added
- Source: `tests/test_footprint_cli.py::test_counted_once_note` (written in this change)
