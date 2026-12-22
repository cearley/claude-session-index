# Design

## Context

See proposal.md for the motivation and the survey's headline numbers. Details the design relies on, from the same
read-only survey (1,535 live transcripts, all four environments, 2026-12-22) and a critic's check of it (1,536 files);
saved in DOMAIN.md by task 1.1:

- **Hook attachments.** Every hook attachment has `hookEvent` and `hookName`. Fields by type:
  - `hook_success`: `command`, `exitCode`, `durationMs`, `stdout`, `stderr`, `content`;
  - `hook_non_blocking_error`: `command`, `exitCode`, `durationMs` and `stderr` (for example `Failed with
    non-blocking status code: /bin/sh: …: No such file or directory`, exit code 127);
  - `hook_cancelled`: `command`, `durationMs`, `timedOut`, `timeoutMs`;
  - `hook_additional_context` and `hook_system_message`: `content`;
  - `hook_blocking_error`: `blockingError`, an object `{blockingError: <text>, command: <script>}` in all 59;
  - `hook_stopped_continuation`: `message`;
  - `async_hook_response`: `processId`, `toolName`, `response`, `stdout`, `stderr`, `exitCode`, and no `toolUseID`.

  `hookName` is `<event>:<tool>` for tool events (`PreToolUse:Bash`, `PostToolUseFailure:Edit`), `<event>:<source>`
  for session events (`SessionStart:startup`) and the bare event otherwise (`Stop`, `UserPromptSubmit`).
  `SubagentStop` attachments appear only in subagent transcripts.
- **Grouping.** Attachments of one tool call share `toolUseID` and `hookName`, and one group can hold several hooks'
  runs. Of the 14,244 groups holding a `hook_additional_context`, 12,933 also hold a `hook_success` and 1,311 don't.
  So attachments can't be paired one to one with the hook that wrote them, and each is a run of its own.
- **Stop summaries** (3,279). `hookInfos` lists every Stop hook run (`command`, `durationMs`); `hookErrors` is a
  list of strings; `failedHookErrorIndexes` indexes into `hookErrors` (absent in 412). 3,059 summaries share their
  `toolUseID` with Stop attachments, and 3,057 of those list commands no attachment has (typically 7–8 hooks against
  5 `hook_success`), among them gate scripts such as `test-gate.sh`; 221 have no attachments. A `hookErrors` item
  whose index isn't in `failedHookErrorIndexes` (66 summaries) is a Stop block's reason, not a failure; 27 have
  `[0]` with one item.
- **Blocks.** Two shapes:
  - a failed result whose text is `PreToolUse:<Tool> hook error: <message>` (67). In 43 the message starts with the
    hook's command, `[<command>]: `, the form the hooks docs give for a hook that exits 2; 24 have no command. None of
    the 43 commands has a run attachment on its call, and no run of any group has exit code 2 or a `deny` in its
    stdout, so the text is the only record of the script;
  - a `hook_blocking_error` attachment (exit code 2), which names its script: 51 `Stop`, and 8 `PreToolUse` each
    followed by a failed result for the same `tool_use_id` whose text is the bare message, with no
    `permissionDecision` (2.1.116).
- **Permission decisions** (from 2.1.322; 38,723 entries). `permissionDecision` sits on the user entry holding the
  tool result; no reject entry holds more than one result. Decisions are `accept` (37,474) and `reject` (395, all
  failed results). Rejects by reason code: `hook:PreToolUse` (67), `hook:tool.check` (47, a plugin's permission
  hook, `Permission to use Bash denied by plugin …`), `classifier:auto-mode` (37, with `classifierCategory`) and
  `classifier:auto-mode:unavailable` (44), `bashMiss:*` (108, commands that needed approval in a session that
  couldn't ask), `rule:*Settings` (22), `safetyCheck` (6), `unknown` (59, of which 52 are `user_reject`). Reason
  type `mode` never occurs in a reject. All 52 `user_reject`s are `AskUserQuestion` (48) and `ExitPlanMode` (4)
  results carrying the user's reply (`… the user said: …`), not refused tool calls.
- **Event log today.** Eight kinds, 44,407 rows in the live DB, of which 1,382 are `error` events. Only
  `first_tool_audit` and `memory_report` read `session_events`, both with `kind = 'tool'`. The live DB is at schema
  and parser version 17.
- **Skill names.** `session_skills` has `(skill_name, source)` with source `tool` (`Skill` calls, plugin skills
  named `<plugin>:<skill>`) or `slash` (with the leading `/`, built-ins such as `/clear` included). Plugins are
  listed in each config dir's `plugins/installed_plugins.json` (version 2: `plugins.<name>@<marketplace>` → a list
  of installs with `installPath`). Most keep skills in `skills/<name>/SKILL.md`; at least one keeps them at
  `<name>/SKILL.md` directly under the install path.
- **Over the limits.** `parsing.py` is 571 lines and `scan_transcript` scores 78. `search.py` (623), `cli.py` (702)
  and `indexer.py` (641) may not grow beyond registration lines.

## Goals / Non-Goals

**Goals:**
- A blocked or denied call is told apart from an ordinary failure everywhere it's shown, and the friction counts
  don't change.
- Everything recorded is in the transcript. Where the transcript can't say (which script made a block whose text
  doesn't name it, why a denial happened before 2.1.322), the output says so.
- Every existing command prints what it prints today.

**Non-Goals:**
- Reading `settings.json` hook configuration, so hooks that never ran don't appear.
- Storing `accept` permission decisions.
- Judging whether a block was justified, or advice on fixing a hook.

## Decisions

### D1: Hook runs and guardrail hits get tables; hit results get event kinds

The roadmap suggested a `hook` event kind for every run. The live transcripts hold about 170,000 hook attachments,
four times the whole event log, and a run has fields an event can't hold. So hook runs go in a new table, and only
tool results a hook blocked or a check denied (a few hundred) change event kind, from `error` to `hook_block` or
`denied`. A hit's own fields (hook name, tool, source, what came next, a 500-character message) go in a second
table. Stop blocks are hits but not events: they aren't tool results, and the event log stays one event per
failed result. Schema step 19 (`0019_hook_activity.sql`, not deferred, like steps 16–18):

```sql
CREATE TABLE session_hooks (
    session_id TEXT NOT NULL,          -- a session id or a child key (A2 D1)
    seq INTEGER NOT NULL,              -- 0-based, transcript order
    ts TEXT,
    hook_event TEXT NOT NULL,
    hook_name TEXT NOT NULL,
    tool_use_id TEXT,
    outcome TEXT NOT NULL,             -- records.HookOutcome
    command TEXT,
    exit_code INTEGER,
    duration_ms INTEGER,
    message TEXT,                      -- up to 500 characters; see D5
    PRIMARY KEY (session_id, seq),
    FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE  -- inert, as on session_events
);
CREATE INDEX idx_hooks_name ON session_hooks(hook_name);
CREATE TABLE session_guardrails (
    session_id TEXT NOT NULL,
    seq INTEGER NOT NULL,              -- 0-based, transcript order
    event_seq INTEGER,                 -- the result's seq in session_events; NULL for a Stop block
    ts TEXT,
    kind TEXT NOT NULL,                -- 'hook_block' or 'denied'
    hook_name TEXT,                    -- hook blocks
    command TEXT,                      -- hook blocks: the hook's command, NULL when the transcript doesn't name it
    tool TEXT,                         -- NULL for a Stop block
    source TEXT,                       -- denials: records.DenialSource
    followed_by TEXT,                  -- records.FollowedBy, or NULL
    message TEXT,                      -- up to 500 characters
    PRIMARY KEY (session_id, seq),
    FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
);
```

Both are snapshot tables, deleted and re-inserted per owner by `write_snapshots` with new `delete_*`/`insert_*`
queries in `sql/indexer.sql`, as for `session_events`. `EventKind` gains `HOOK_BLOCK = "hook_block"` and
`DENIED = "denied"`; a `hook_block` event is named by the hook name and a `denied` event by the tool, with the
result text as detail, like `error` events.

Alternatives: one wide `session_events` with nullable columns (rejected: every existing row would carry six empty
columns); `hook` events for every run (rejected for size); Stop blocks as events (rejected: friction would have to
tell them from result events, and the summary rules would have to run inside the event extraction).

### D2: A pure pass after the scan; `parsing.py` doesn't change

`session_index/hook_shape.py` (part of the parsing boundary, DOMAIN.md invariant 4; imports only `records`, `text`
and the stdlib) has:
- `failed_results(entry)`: the failed `tool_result` blocks of one user entry, in order, by exactly the rule
  `parsing._extract_user_events` uses for `error` events (`classify_user_entry` is `TOOL_RESULT_ONLY`, and
  `is_error is True`). `parsing.py` is changed to call it, so the two can't drift;
- `runs(entries) -> tuple[HookRun, ...]` (D5);
- `guardrails(entries, correction_patterns) -> Guardrails`: every hit (D3), with what came next (D4), each result hit's
  index among the transcript's failed results, and how many failed results there are;
- `relabel(events, guardrails) -> Relabelled | None` (None when the two walks disagree): the event log with each hit result's `error` event, found by that
  index among the `error` events not named `api_error`, replaced by a `hook_block` or `denied` event; and each hit
  given its `event_seq`.

`transcript_scan.scan` calls `runs`, `guardrails` and `relabel` after `scan_transcript`, puts the runs and hits on
`records.Snapshots` (`hooks`, `guardrails`) and the relabelled events in place of the scan's. `_count_friction` has
already counted the `error` events by then, so friction counts can't change. If the number of failed results
`guardrails` counted differs from the number of non-`api_error` `error` events, `relabel` leaves the events as they
are, the hits keep a NULL `event_seq`, and `scan` prints one warning naming the file to stderr; the session still
indexes (`indexer.py` calls `scan` outside `_upsert_session`'s error handling, so raising would stop the pass).

`parsing.py` changes only to call `hook_shape.failed_results` and `text`'s correction functions (D4), and for the
`PARSER_VERSION` bump; it shrinks. A child goes through the same `scan`, so its rows are written under its child key.

Alternative: classifying inside `_extract_user_events` (rejected: an attachment-matched block needs state from an
earlier entry, which would mean a new argument through `scan_transcript`, which is over the threshold).

### D3: Classifying a hit

The spec gives the rules and the source order. A failed result is checked in this order: a `hook_blocking_error`
seen earlier for its `tool_use_id`; the text prefix `^(\w+):(\S+) hook error: (?:\[([^\]\n]+)\]: )?`, whose third
group is the hook's command; `permissionDecision` (hook, then
the `AskUserQuestion`/`ExitPlanMode` exclusion, then the denial source rules); then, only without a
`permissionDecision`, the entry's `toolDenialKind`; then, with neither, the denial phrases, a module constant mirrored
in DOMAIN.md. Task 1.1 found `toolDenialKind`: from 2.1.325 it marks every denial, including 27 refusals by the user
that have no `permissionDecision`. It comes second because its values are coarser (`permission-rule` covers hooks,
rules and safety checks, and `user-rejected` covers commands no one was there to approve).

| Phrase the text starts with | Source |
|---|---|
| `The user doesn't want to proceed with this tool use` | `user` |
| `Permission for this action was denied by the Claude Code auto mode classifier` | `classifier` |
| `The server-side auto mode classifier` | `classifier` |
| `Permission for this action has been denied. Reason: ` | `classifier` |
| `Permission for this tool use was denied` | `other` |
| `Permission to use ` … ` has been denied` | `other` |

The command pattern needs `]: ` right after the first `]`, so a message that opens with its own tag (`[OMC READ BUDGET]
Denied: …`, live) isn't read as a command. A command that itself contains `]` is recorded as unnamed, not cut short;
none of the 43 does.

A text-only denial is never `rule`, `unapproved`, `mode` or `safety`: older versions didn't say why. Stop blocks are
the `blocked` runs of `runs` with hook event `Stop` or `SubagentStop`; `guardrails` takes them from the same
function, so a Stop block appears once whether an attachment or a summary recorded it.

### D4: What came after a hit

From the hit on, `guardrails` looks for the first user-side entry: a real prompt, slash command or interrupt, by
`text.classify_user_entry`, passing over `isMeta` entries (a Stop block is followed by Claude Code's own `Stop hook
feedback:` entry, which reads as a real prompt). An assistant `tool_use` block before it ends the search with nothing. Interrupt
markers are matched on the entry's raw text, because `classify_user_entry` returns empty text for them. For a `user`
denial, the result's text after `the user said:` is checked for a correction first, and an interrupt ending
`for tool use]` right after the hit is skipped (Claude Code writes one with every rejection). A correction is
checked on the full prompt, not the 100-character event detail. To keep one definition, `parsing._normalize_for_match`
and `_is_correction` move to `text.py` (group 0) and both modules call them.

### D5: Hook runs

One run per hook attachment, outcome by type (spec table). `message` holds what explains the outcome, up to 500
characters: `stderr` for `error`, `blockingError.blockingError` for `blocked` (`blockingError.command` is its
command), `message` for `stopped`, `content` for `message`, `timed out after N ms` for a `cancelled` run whose
`timedOut` is true, and nothing for `ran` and `context` (`stdout` can be tens of kilobytes; the context's size is
already a footprint `hook` piece). `exitCode` and `durationMs` are read as integers, a numeric string accepted.

A `stop_hook_summary` adds the runs the spec lists, after the attachments of its `toolUseID` are known: a `ran` run
for each listed command no attachment run or added block has (a blocked run's command is its `blockingError.command`),
an `error` run per failure and a `blocked` run per block reason no attachment's message matches, item by item (two live summaries have two reasons
and one attachment). Stop attachments come before their summary in all 3,060 live cases, and no summary lists a
command twice, so one pass with commands matched as a set is enough.

An async hook writes only an `async_hook_response`, so its run counts once (task 1.1): the live async hook
(`project-memory-posttool.mjs`) has no `hook_success`, and the one logged next to each response is another hook's.

### D6: `sessions hooks`

`sql/hooks.sql` (`HookSQL`) holds a `{where}`/`{owner}` template for the summary (`session_hooks` and
`session_guardrails` rows in one `UNION ALL`, grouped by hook name) and templates of the same slots for `--name`'s session list and
its failing and blocking commands. Filters come from `search_filters.Filters` (the window and automated conditions `cost` uses,
applied to the owning session). `--agents` fills `{owner}` with new per-row entries in `search_filters.OWNER_FILLS`
for the two tables, as footprint's are (each row kept with its owner, a child key's rows counting for the session
before its `/`), not the summed fills `cost` uses. `--name X` matches `hook_name = X OR hook_name LIKE X || ':%'`
with `LIKE` escaping. A hit named by a reason code (`hook:tool.check`) gets a line of its own with 0 runs, and
`--name hook` matches it; DOMAIN.md says so. `session_index/hooks_cli.py` runs the queries and prints; records go in
`records/hooks.py` with a `tests/test_records.py` check per query.

### D7: `sessions postmortem`

`session_index/postmortem.py` builds a frozen `records.Postmortem` from read-only queries in `sql/postmortem.sql`
(`PostmortemSQL`): the session row, its and its children's events, hook runs, hits and `session_skills`, and the
children from `SubagentSQL.children_of`. It reuses:
- `footprint.load` for the last and peak size, the turn count and `has_shapes`, and `footprint.top_groups` over all
  the session's pieces for the top 3 (`load`'s groups are per segment);
- `footprint.py`'s MCP server rule (the name between `mcp__` and the next `__`), written in Python because the section
  is built from event rows already read;
- `agents_cli.tree` for the subagent nesting;
- `resolve_session_prefix` and `session_header` for the id, as `sessions footprint` does (an ambiguous prefix raises
  `AmbiguousSessionId`, which `cli.main` already reports with exit status 1).

The Hooks section shows footprint bytes per hook event, because footprint names `hook` pieces by event, not by hook
name. Children have no `corrections` column, so the Friction section is the session's own counts and each child line
carries its interrupts and tool errors. `postmortem_cli.py` prints the sections, one function per section, so the
printer stays under the complexity threshold and the tests can check one section at a time. The notes for missing
data read the session's `cc_version`, `parser_version` and the footprint's `has_shapes`.

### D8: Retired skills

`session_index/skill_inventory.py` builds the set of defined names (spec, "Where definitions are looked for"):
- config dirs are the parents of `SkillsArgs.projects_dirs` (which honours `--projects-dir`);
- each plugin's install paths come from `installed_plugins.json`, every install of every listed plugin counting;
- project dirs are the distinct `cwd`s of the sessions that used each candidate name, read by one query, and their
  parents up to the nearest folder holding `.git`;
- a skill folder gives two names, the folder's and the frontmatter `name`'s, because the skills docs say either
  invokes it, and a plugin skill's bare name too. Live, only `oh-my-claudecode`'s `plan` and `review` (named
  `omc-plan` and `omc-review`) differ from their folders;
- the built-in list is `session_index/builtin_commands.txt`, package data read by path as `format_known.txt` is.

Then it lists the used names not in the set, from one query over `session_skills` grouped by name and source
(`sql/skill_inventory.sql`, `SkillInventorySQL`, with `{skills}` and `{events}` slots for `--agents`). The event log
gives each name's last use, but not its count: about 1,300 live sessions were last parsed before the log existed and
can't be parsed again, because their transcripts are gone. Only two things are parsed:
`installed_plugins.json`, and the `name:` line of a `SKILL.md`'s frontmatter, read with a line match because the
package has no YAML dependency. A nested skill (`<path>:<name>`) is checked at the one path its name gives; the tree
isn't walked. `claude plugin list --json` is the documented source for install paths, but it reports one config dir
per run and needs `claude` on the PATH, so the file is read directly. `cli_usage.cmd_skills` calls it when `--retired`
is given, and rejects `--retired` with a name (exit status 2).

Not found, so possibly listed as retired while still installed: skills from folders added with `--add-dir`,
project skills whose `cwd` is gone, and commands a plugin's mod registers in code (live: `/home`), which no file
names. The command prints a line saying so.

The built-in list starts from the commands page of the Claude Code docs, with the version it was taken from in a
comment, plus every slash name in the live index with no file definition that task 6.1 confirms is built in. It will
go stale; a new built-in shows as retired until added, which is visible and harmless.

### D9: CLI and limits

`hooks` and `postmortem` each register with four lines in `cli.py` (the `SUBCOMMANDS` entry, the `HANDLERS` entry,
and the import in both import branches). `cli_args.py` gets one parser helper per new subcommand, each under 35
statements, and `--retired` on `skills`. `search.py` and `indexer.py` don't change. Both new commands open the DB
read-only (`?mode=ro`) and never migrate; a DB without the step-19 tables reads as having no hook runs or hits.

### D10: The skill

`skills/session-index/SKILL.md` gets a UC6 section: questions about why a session went wrong, a hook getting in the
way, permission denials or unused skills go to `postmortem`, `hooks` and `skills --retired`; comparing two sessions
means running `postmortem` on both and comparing section by section, quoting the hits.

## Risks / Trade-offs

- **The transcript format is internal.** The docs say it "changes between versions", so a later Claude Code may rename
  these fields. Only the bracketed block text is documented. (The docs do describe a `permissionDecision`, but it's a
  hook's output field with other values, `allow`/`deny`/`ask`/`defer`; DOMAIN.md says so.) The format canary (A5)
  reports new and vanished attachment types and top-level fields (`permissionDecision` is one), and the text prefix
  rule doesn't depend on them.
- **Some blocks don't name their script** (24 of 67 live). `sessions hooks --name` counts them as `script not
  recorded` rather than guessing from the commands that ran under that name.
- **What-came-next is a heuristic.** An interrupt after a block may be about something else. It is reported as a
  count next to the blocks, labelled as a sign rather than a cause.
- **The relabel depends on the two walks agreeing.** They share `failed_results`, a test covers an entry mixing text
  and results, and a mismatch degrades to unlabelled events with a warning instead of stopping the index pass.
- **Rows.** About 170,000 hook rows. A run row is small (no stdout), and `write_snapshots` already rewrites
  thousands of rows per session.

## Migration Plan

Schema step 19 adds the two tables to an existing DB (and `schema.sql` gets them for a new one). `PARSER_VERSION`
19 re-parses every session and child once on the next pass, from the archive where the source is gone (A1), which
also relabels their blocked and denied `error` events. Friction counts are unchanged by construction (D2), and task
3.5 checks it on real transcripts. Rollback: an older release ignores the two tables. It leaves the new
events of an unchanged session as they are (its stamp, 19, isn't older), and a session it does re-parse gets `error`
events and stamp 18 again, which the next upgrade re-parses; a full revert takes a forced re-index. No shipped query
reads `error` events.

## Open Questions

None blocking. The built-in list's contents are settled in task 6.1.
