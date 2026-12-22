# Proposal

## Why

When a session goes badly, the cause is often the setup rather than the task: a hook that blocked the right command, a
permission rule that denied a tool, a skill that never loaded, or context filled by hook output. The index can't show
any of this. It counts tool errors, but a hook's block, a permission denial and a failed `Bash` call are all the same
`error` event, and hook runs aren't recorded at all. Use case UC6 ("why did this session go wrong, and is it my
setup?") needs a post-mortem that separates them. Roadmap item A4
(`docs/2026-12-tool-comparison-and-phase-4-roadmap.md` § A4, "Suggested order" step 4) covers it, and A3 is done, so
A4 is next.

The roadmap asks first how hook activity shows up in the transcripts. A read-only survey of the 1,535 live
transcripts in all four environments (2026-12-22, Claude Code 2.1.112–2.1.353) found:
- **Hook runs are `attachment` entries.** Each has `hookEvent` (`PreToolUse`, `PostToolUse`, `Stop`,
  `SessionStart`, …) and `hookName` (the event, plus the tool or source for tool and session events:
  `PreToolUse:Bash`, `SessionStart:startup`). There are eight hook types: `hook_success` (114,592, with `command`,
  `exitCode`, `durationMs`), `async_hook_response` (37,399), `hook_additional_context` (14,477),
  `hook_non_blocking_error` (711, with `command`, `stderr` and `exitCode`), `hook_system_message` (221),
  `hook_blocking_error` (59, a hook that exited 2, with its message and command), `hook_cancelled` (41, mostly
  timeouts) and `hook_stopped_continuation` (30).
- **Stop hooks also write a summary.** A `system` entry with subtype `stop_hook_summary` (3,279) lists every Stop
  hook run (`hookInfos`), including runs that have no attachment (most summaries list two or three more hooks than
  there are attachments), plus their errors and block reasons (`hookErrors`) and whether one stopped the turn.
- **A PreToolUse block is a failed tool result.** Most (67) have text starting `PreToolUse:<Tool> hook error: `
  followed by the hook's message. 43 of them name the script in brackets, as the hooks docs describe
  (`hook error: [<command>]: <message>`), and 24 don't, so those can only be attributed to a hook name
  (`PreToolUse:Bash`). None of the 43 scripts has a run attachment on that call, so the text is the only record of
  it. The other 8 follow a `hook_blocking_error` attachment, which names the script.
- **Permission decisions are recorded from 2.1.322.** A tool-result user entry carries `permissionDecision`
  (`decision` `accept` or `reject`, `source`, `reasonType`, `reasonCode`, and `classifierCategory` for auto mode).
  All 395 rejects are failed results. By reason code: hooks (`hook:PreToolUse` 67, a plugin's permission hook
  `hook:tool.check` 47), the auto-mode classifier (81), commands that needed approval no one could give
  (`bashMiss:*`, 108), permission rules (22) and safety checks (6). The 52 rejects with source `user_reject` are all
  the user answering `AskUserQuestion` or `ExitPlanMode`, not refusals. Older transcripts have only the result text,
  which starts with one of a few fixed phrases.
- **Hook feedback the model reads** is already measured by A3's footprint (`hook` pieces, by hook event), so the
  post-mortem can show what hooks added to the context without new measurement.

## What Changes

1. **Every hook run is recorded.** A new `session_hooks` table holds one row per hook attachment, plus one per Stop
   hook run, error or block that a `stop_hook_summary` lists and no attachment records: its place in the transcript,
   time, hook event, hook name, the tool call it belongs to, its outcome (`ran`, `context`, `message`, `blocked`,
   `error`, `cancelled`, `stopped`), and the command, exit code, duration and message when the entry has them.
2. **Blocks and denials are guardrail hits.** A new `session_guardrails` table holds one row per hit: a tool call a
   hook blocked (named by hook name, with the hook's command when the transcript names it), one a permission check
   denied (with its source: `user`, `classifier`, `rule`, `unapproved`, `safety`, `mode` or `other`), or a Stop hook's
   block. Each row has the tool, a message of up to 500 characters, and what came next.
3. **Hit results get their own event kinds.** In the event log, a blocked tool result becomes a `hook_block` event
   (named by hook name) and a denied one a `denied` event (named by tool), each with the result text as detail, in
   place of the `error` event it gives today. Other failed results stay `error` events. Stop blocks aren't tool
   results and aren't events. The event log has ten kinds.
4. **Friction counts don't change.** Tool errors still count every failed tool result, blocks and denials included,
   so `sessions friction` and the stored counts print what they print today.
5. **A block can mislead the agent.** Each hit records what came next: an interrupt, a correction (a prompt matching
   `correction_patterns`, or for a user's rejection, the reply in the result), or neither, judged by the next
   user-side entry before any further tool call.
6. **`sessions hooks [--name X] [--days N | --week | --month]`** lists each hook name with how often it ran, added
   context, blocked, errored, was cancelled or stopped a turn, and how often a block was followed by an interrupt or
   correction. `--name` takes a hook name (`PreToolUse:Bash`) or a hook event (`PreToolUse`) and then lists that
   hook's sessions and the commands that failed or blocked. `--agents` adds subagent transcripts.
7. **`sessions postmortem <session>`** takes a full id or a prefix and prints, for the session and its subagents:
   - skills and slash commands in order of first use;
   - MCP calls by server, with failures;
   - hooks: runs per hook name and outcome, what each hook event added to the context (from the footprint), and every
     block, error and cancellation, with its message;
   - guardrail hits in order: hook blocks and permission denials by source, each with what came next, then other tool
     errors by tool;
   - friction counts;
   - footprint highlights: context size at the end and at its peak, and the three biggest piece groups;
   - compactions, with their trigger and the size before and after;
   - subagents, each with its own counts.

   Each section says when the transcript's Claude Code version didn't record what it needs.
8. **`sessions skills --retired`** lists skills and slash commands that have uses in the index but no definition on
   disk now: not in any environment's `skills/` or `commands/`, any installed plugin's, the `.claude/` of a project
   they were used in or its parent folders up to the repository root, or the shipped list of Claude Code's built-in
   commands. A skill's frontmatter `name` counts as well as its folder name. Each line shows the last use.
9. **The skill routes UC6 questions** ("why did that session go wrong", "is a hook getting in the way", "which
   skills did I stop using") to these commands, and compares a good session with a bad one by running `postmortem`
   on both.
10. **Re-parse:** `PARSER_VERSION` goes from 18 to 19, so the first pass after upgrading records hook runs and hits,
    and relabels blocked and denied events, for every existing session and child, from the archive where the source
    is gone.

Existing commands print what they print today. Schema step 19 adds two tables.

## Capabilities

### New Capabilities
- `hook-activity`: what a hook run records and its outcome, Stop summaries, how blocks and denials are recognized,
  attributed and sourced, what counts as a hit followed by an interrupt or correction, and `sessions hooks`.
- `session-postmortem`: `sessions postmortem <session>`: its sections, what each draws on, and how a section says
  its data wasn't recorded.
- `skill-inventory`: where a skill or slash command's definition is looked for, the built-in list, and
  `sessions skills --retired`.

### Modified Capabilities
- `event-log-audit`: the event log has ten kinds; a blocked or denied tool result is a `hook_block` or `denied`
  event, not an `error` event.
- `usage-signals`: tool errors still count blocked and denied results, and not Stop blocks (a new scenario keeps
  today's counts).
- `session-indexing`: `PARSER_VERSION` 19 re-parses existing sessions once.

## Impact

- **Code:**
  - `session_index/hook_shape.py` (new, pure, part of the parsing boundary): hook runs, guardrail hits and the
    relabelled event log, run by `transcript_scan.scan` after the scan;
  - `records/hooks.py` (new): `HookRun`, `HookOutcome`, `GuardrailHit`, `DenialSource`, `FollowedBy` and the query
    records; `records/transcript.py`: the two event kinds;
  - `text.py`: takes `parsing.py`'s correction matching, so both modules share it;
  - `parsing.py`: calls `hook_shape.failed_results` and `text`'s correction functions, and bumps `PARSER_VERSION`;
    it shrinks, and `scan_transcript` is not changed;
  - `sql/indexer.sql`: the two tables' delete and insert queries; `sql/hooks.sql` (`HookSQL`), `sql/postmortem.sql`
    (`PostmortemSQL`), `sql/skill_inventory.sql` (`SkillInventorySQL`), `sql/migrations/0019_hook_activity.sql`,
    `schema.sql`;
  - `search_filters.OWNER_FILLS`: per-row fills for the two tables, for `--agents`;
  - `transcript_scan.py`, `records.Snapshots` and `index_writers.py`: the new rows;
  - `hooks_cli.py`, `postmortem.py` and `postmortem_cli.py` (new), registered in `cli.HANDLERS`; `cli_usage.py` and
    `skill_inventory.py` (new) for `--retired`, with `builtin_commands.txt` as package data;
  - `cli_args.py` and `records/args.py`: the new subcommands and flag.
- **Data:** about 170,000 hook rows across the live transcripts, four times today's events; a few hundred
  guardrail rows, and about as many `error` events relabelled.
- **Docs:** DOMAIN.md gets the hook and permission shapes, the two tables and the two event kinds; README, CLAUDE.md
  and the skill describe the commands.
- **Not in scope:**
  - guessing the script behind a block whose text doesn't name it (24 of the 67);
  - blocks of events other than tool calls and Stop (the docs list more, such as `UserPromptSubmit` and `PreCompact`;
    none has been seen live). An attachment for one is still recorded as a `blocked` run;
  - reading hook configuration from `settings.json` to list hooks that never ran;
  - judging whether a hook's block was right;
  - `command_permissions` attachments and `permission_retry` system entries;
  - storing `accept` decisions (37,474 rows that say a call was allowed).
