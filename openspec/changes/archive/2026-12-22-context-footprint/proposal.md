# Proposal

## Why

When a session runs out of context, or compacts sooner than expected, there's no way to see what filled it. The
index stores a session's total tokens (`session_models`) but not how the context grew turn by turn, and nothing
measures the parts that went into it:
- the tool results;
- the skill bodies;
- the reminders and hook output Claude Code adds;
- the system prompt and tool definitions sent with every request.

Use case UC6 ("what filled my context") is waiting on this, and A4's post-mortems need it for their footprint
highlights. Roadmap item A3 (`docs/2026-12-tool-comparison-and-phase-4-roadmap.md` § A3, "Suggested order" step 4)
covers it, and A2 is done, so A3 is next.

A read-only survey of the live transcripts on this machine (December 2026; 544 files, Claude Code 2.1.112–2.1.353)
settled what can be measured:
- **Context size per API call is exact.** Every assistant message carries `usage`. Its input tokens plus
  cache-read and cache-creation tokens is the context that call sent.
- **Reminders and hook context are measurable from 2.1.322 on.** In those versions every `attachment` entry that
  reaches the model carries `rendered`, the exact text sent, with its attachment type (`skill_listing`,
  `nested_memory`, `hook_additional_context`, …). The attachments that have no `rendered` (`hook_success`,
  `async_hook_response`, `prompt_snapshot`, …) are bookkeeping the model never sees. On 2.1.322 and later, 504 of
  the 504 transcripts have `rendered`. On older versions, none do.
- **The fixed overhead is measurable from 2.1.322 on.** In those versions an `api-request-shape` entry holds the
  request's system prompt and full tool definitions. In the first session surveyed these were 7 KB and 37–44 KB,
  and the tool definitions grew as deferred MCP tools loaded. Each turn's request is the last `api-request` before
  it (927 of 927 in that session).
- **Meta entries need their own rules.** About 400 `isMeta` user entries (messages from other sessions, hook
  feedback, skill bodies without the usual prefix) read as real prompts to today's text rules. Footprint sorts
  them by their fields instead.
- **Bytes are only an estimate of tokens.** Over 1,330 turn-to-turn context deltas, the measured bytes came to a
  median 2.2 bytes per token (2.7 counting thinking signatures). Thinking is redacted in these transcripts
  (`display: updates`), so its tokens can't be measured and show up as an unexplained part of each delta.

## What Changes

1. **Every API call is a turn with its usage.** A new `session_turns` table holds one row per distinct assistant
   message: its number in the transcript, time, model, and input, cache-read, cache-creation and output tokens.
   Context size is input plus cache-read plus cache-creation. Duplicate streamed chunks count once, as in
   `session_models`.
2. **What went into the context is measured, in bytes, before cleaning.** A new `session_footprint` table holds one
   row per piece the model was sent: the turn it first went into, its kind, a name, and its bytes. The kinds are
   - `system`: the system prompt;
   - `tool_def`: a tool definition, named by tool;
   - `prompt`: a real user prompt or slash command;
   - `tool_result`: a tool result, named by tool;
   - `mcp_result`: a tool result from an `mcp__` tool;
   - `skill`: an injected skill body, named by skill;
   - `reminder`: a rendered attachment or an inline `<system-reminder>` block, named by attachment type;
   - `hook`: hook context and hook feedback, named by hook event;
   - `compaction`: a compaction summary;
   - `assistant`: the assistant's own text and tool calls, which go into the next turn;
   - `other`: harness text that is none of these (local-command output, task notifications, messages from other
     sessions).

   Bytes are measured on the raw transcript text, so F1's cleaning (which strips reminders from search text)
   doesn't hide them. Each `api-request-shape` contributes `system` and `tool_def` rows once, at the first turn
   that used it, and a later shape contributes only what changed.
3. **Tokens are estimated, and labeled as estimates.** A new config key, `footprint_bytes_per_token` (a number
   above 0, default 2.5), converts bytes to tokens. Each turn also shows the part of its context growth the
   measured pieces don't explain (thinking, images, and anything older Claude Code versions didn't record).
4. **`sessions footprint <session>`** takes a full id or a prefix. It prints:
   - context size over the session, one line per turn: the turn number, the context size, its growth, and the
     biggest piece added since the last turn;
   - compactions, where the size drops;
   - the top pieces by kind and name.

   It lists the 20 turns that grew most and every turn where the size dropped; `--all` lists every turn. The top
   pieces are listed per segment between compactions. Both forms say that a piece counts once, when added, though
   it is resent on every turn until a compaction drops it.
5. **`sessions footprint --by kind|tool|mcp|skill|reminder|hook|tool_def`** ranks pieces across sessions, with
   `--week`, `--month` or `--days N` as in `sessions cost`: total bytes, estimated tokens, piece count, and in how
   many sessions. `--by mcp` groups by MCP server. `--agents` adds subagent
   transcripts, as A2's `--agents` does for `cost` and `tools`. (The bare word `footprint` becomes the new
   subcommand, so `sessions search footprint` is how to search for that word.)
6. **Subagent transcripts get footprints too.** A child is parsed by the same scan, so its turns and pieces are
   written under its child key. They appear only with `--agents`.
7. **Older transcripts degrade, and say so.** Before Claude Code 2.1.322 there are no `rendered` attachments and
   no request shapes, so only prompts, tool results, skill bodies, inline reminders, compactions and assistant
   output are measured. `sessions footprint` prints a line saying the fixed overhead and attachments weren't
   recorded by that version.
8. **Re-parse:** `PARSER_VERSION` goes from 17 to 18, so the first pass after upgrading writes footprints for every
   existing session and child, from the archive where the source is gone.

The output of existing commands doesn't change. Schema step 18 adds two tables.

## Capabilities

### New Capabilities
- `context-footprint`: what a turn and a footprint piece record, how each piece's kind, name and turn are decided,
  the token estimate and its config key, `sessions footprint <session>` and `sessions footprint --by`.

### Modified Capabilities
- `session-indexing`: `PARSER_VERSION` 18 re-parses existing sessions once, so they get footprints.

## Impact

- **Code:**
  - `session_index/footprint_shape.py` (new, pure, part of the parsing boundary): entries in, turns and pieces out;
  - `records/footprint.py` (new), `sql/footprint.sql` (`FootprintSQL`) and
    `sql/migrations/0018_context_footprint.sql`, plus `schema.sql`;
  - `transcript_scan.py` and `records.Snapshots`: the scan runs the new pass, and the snapshot carries its output;
  - `index_writers.py`: writes the two tables with the other snapshot tables;
  - `footprint_cli.py` (new): the two `sessions footprint` forms, registered in `cli.HANDLERS`;
  - `cli_args.py`: `build_parser` split first (it is over the statement limit), then the subcommand;
    `records/args.py`: its arg record;
  - `search_filters.py`: takes `search.py`'s `{owner}` fills, so both modules share them;
  - `records/settings.py` and `config.py`: `footprint_bytes_per_token`;
  - `parsing.py`: only the `PARSER_VERSION` bump.
- **Data:** the largest live session has 936 turns, and the one surveyed first has about 2,000 pieces for 927. Across 544 transcripts the two
  tables will hold some hundreds of thousands of rows. The first pass after upgrading re-parses every session once.
- **Docs:** DOMAIN.md gets the measured shapes and the two tables. The README, the config table and the skill
  describe the new command and key.
- **Not in scope:**
  - `api-request-blob` entries (the request's message blocks, which `rendered` and the message content already
    cover);
  - measuring thinking or images;
  - telling which pieces were dropped by a compaction, or which were served from the cache;
  - advice on what to cut;
  - a per-turn timeline for one subagent (`sessions footprint` takes session ids only);
  - A4's hook post-mortems.
