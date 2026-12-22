# Domain baseline: objects and ontology

Status: **Phase 1 complete (F0-F8)** (parser versioning, the session_id
collision warning, the shared `text.py` noise-classification module,
Agent/Skill/slash-command tracking via the new `session_skills` table, real
compaction detection, active-time tracking, Project promoted to a real entity
with cwd/git_branch/cc_version/entrypoint capture, model/exchange-count accuracy
via the new `session_models` table, `machine`/`tags` cleanup, client attribution
with a `default_client` fallback, and the LaunchAgent pointed at the real
`uv tool` entrypoint), on top of the v0.5.0 baseline (commit `old-history`). The
direct-API `synthesize` CLI command was also removed -- cross-session
synthesis is now only the in-session, skill-driven subagent path. The schema
was migrated and force-backfilled against the live `sessions.db` on
2026-12-12 (see invariant 2). **Phase 2 in progress:** N1 landed (full-text
search now covers Claude's replies and compaction summaries, not just the
user's messages -- see **SessionContent** below); N2 landed (files touched,
via the new `session_files` table -- see **Files touched** below); N3 landed
(`sessions resume [--project .|<name>] [--branch <b>]`, serving UC5 --
"where did we leave off"). N3 adds no table: it composes existing data
(`find(branch=...)`, the latest `compaction_summary` topic, files touched)
with one new raw-JSONL read (`last_messages()`, now `resume.last_messages()`, reusing the F1
`text.py` cleaning rules) for the handful of most recent prompts and
Claude's last reply, which `session_content`'s one-row-per-role shape can't
recover on its own. N6 landed (`sessions.is_automated`, fixes G5 -- see the
**Session** table above); `recent`, `find` and `analytics` now exclude
automated sessions by default (`--include-automated` opts back in). N5
landed as `sessions activity` (renamed from the roadmap's "timesheet" --
see **Activity by day** below), with a `--format freshbooks` opt-in for
billing use on top of a neutral default. N4 landed as `sessions cost` (token
usage, cache-hit-rate, and an opt-in estimated-cost column -- see **Model
usage** below); it adds no table. N7 landed (the ordered event log,
`session_events`, and `sessions audit first-tool` -- see **Ordered event
log** below). N8 landed (friction signals: four counts on **Session**,
`sessions friction`). N9 landed as `sessions report memory`, a query over
the event log with no new table (see **Ordered event log** below). N10
remains deferred. **Phase 4:** A1 landed (the compressed raw archive, a
byte-exact gzip copy of every session's files, recorded in `archive_files`
-- see **Archived file** below; invariants 2, 3 and 4 name what it changes).
Scope: what the code actually models today. For planned additions (skills, files,
events, cost, etc.) see the earlier usage review and roadmap, which isn't published.
This document doesn't repeat that roadmap's defects/gaps catalog — it exists so a reader
can answer "what is a Session, a Topic, a Project, an Environment here?" without
reverse-engineering four source files first.

## Source of truth

The real domain object is a **Claude Code session transcript**: one JSONL file at
`<projects_dir>/<project-dir>/<session_id>.jsonl`. Everything in `sessions.db` is a
*derived projection* of that file, rebuilt from it on (re)index. Two independent code
paths read the raw JSONL and derive facts from it — `SessionIndexer._parse_session`
(full parse, batch/hook-triggered) and `topic_capture.py`'s tail-reader (live, hook-only,
no DB dependency for its primary output, the status-line topic file). Both now answer
"what counts as noise in a user message" the same way, via `session_index/text.py`
(roadmap F1): `classify_user_entry()` labels a raw `type:"user"` entry as real text, a
slash command, an injected skill body, harness-wrapper noise, a compaction summary, an
interrupt marker, or a tool-result-only entry; `clean_user_text()` is the convenience
form used for titles and the search index. `text.py` only strips harness wrappers
(`<system-reminder>`, `<local-command-*>`, `<task-notification>`, `<command-message>`)
and classifies entry shape — it has no opinion on whether a message is a *good topic*
candidate; `topic_capture.py` keeps its own filler-word skip list for that, layered on
top of `text.py`'s classification.

Since A1 the index also keeps its own byte-exact gzip copy of each session's files
(**Archived file** below), because Claude Code deletes transcripts. The transcript is
still the source of truth while it exists; once it's gone, its copy stands in for it
(invariant 2).

## Subagent transcripts (A2)

A session's subagents write transcripts of their own, beside the session's. Recorded from a read-only survey of
all four environments (December 2026); `session_subagents` (**Subagent** below) indexes them.

- **Location:** `<projects_dir>/<project-dir>/<session_id>/subagents/agent-<agent-id>.jsonl`, always under the
  session's own folder (about 970 files in all; none at project level). That folder also holds files that aren't
  agents: `agent-<id>.meta.json`, `agent-<id>.forked-skill.json` and `.forked-skill.marker.json`, and a
  `model-calls/` folder; the session folder beside `subagents/` holds `tool-results/` and `session-memory/`.
- **Agent ids:** hex of 6, 7, 16 or 17 characters (235 are 6-7), or a name prefix: `a<name>-<hex>` for a named
  agent (`ahelper-…`, `aux-writer-…`). Short ids repeat across sessions, so an agent id alone isn't a key.
- **Harness agents** are started by Claude Code itself, not by a session: ids starting `aprompt_suggestion-`
  (136 files), `acompact-` (22) and `aside_question-` (4). They aren't indexed.
- **Metadata** (`agent-<id>.meta.json`, beside 662 files): `agentType`, `description`, `toolUseId` (the parent's
  call), `finished` (`true` or absent), `spawnDepth`, optional `parentAgentId` (a nested agent, 32 files),
  `teamName` (a team's teammate, 35 files) and `stoppedByUser`, plus `isBuiltIn`, `model`, `requestShape`
  (`background`, …) and others the index doesn't read. The 311 files without one are all in `~/.claude`,
  written by Claude Code 2.1.25-2.1.39.
- **Entries** are session-shaped: `sessionId` is the **parent's** id, `agentId` the file's id (both hold for the
  files without metadata too), and `isSidechain` is true. The task prompt is the first `user` entry, which isn't
  always the first entry (93 files start with an `attachment`, 9 with a `fork-context-ref` carrying
  `parentSessionId`). Entry types include `api-request`, `api-request-blob` and `api-request-shape`, which session
  transcripts may not have.
- **The parent's call:** an `Agent` `tool_use` (`subagent_type`, `description`, `prompt`) starts a child, or a
  `Skill` call for a forked skill. The tool result's entry carries `toolUseResult.agentId` (about 520 `Agent` results
  and 42 `Skill` results), and `meta.toolUseId` matches a parent call in 191 of 205 checked cases.
  `toolUseResult.status` says what the result means: `completed` (the agent's report), `forked` (a skill fork,
  with `background: true` when it runs on), or only a launch: `async_launched` (a background agent, 363 of the 522 `Agent`
  results that carry a status object) and `teammate_spawned` (a teammate, 35). A background agent's completion reaches the parent later as a
  `<task-notification>`; its metadata's `finished` records it.
- **Nested agents:** a nested child's starting call is in its parent agent's transcript, not the session's (all
  45 checked).
- **Teams:** teammates are subagents whose metadata has `teamName`; no other transcript holds them, and no
  top-level transcript has a `TeamCreate` call.
- **Orphans:** 115 folders in `~/.claude` (362 files, all 162 harness files among them; last written
  January-March 2026) sit beside no `<session_id>.jsonl`: Claude Code's cleanup removed the session transcripts
  and left the folders. None of those sessions is in `sessions` or `archive_files`, so the index has no session
  to attach them to, and they aren't indexed (a stub session would add a fake row to every session count). If a
  session transcript reappears, the normal walk indexes it and its children. That leaves about 610 children
  with a session.

## What the model is sent (A3)

What a transcript records of each API request, from a read-only survey of the 544 live transcripts in all four
environments (2026-12-21, Claude Code 2.1.112-2.1.353). The context footprint is built from it.

- **Usage:** each assistant message's `message.usage` gives `input_tokens`, `cache_read_input_tokens`,
  `cache_creation_input_tokens` and `output_tokens`; the first three sum to the context that request sent. A
  message streamed as several entries repeats its final usage on each. 17 assistant entries have model
  `<synthetic>` (made by Claude Code, not the API). No message id appears in two files, so a resumed or forked
  session doesn't repeat its parent's turns. The largest session has 953 turns; 63 turns are smaller than the one
  before (compactions).
- **Rendered attachments** (from 2.1.322; none of the 40 older files have them): an `attachment` entry the model
  is sent carries `rendered`, a list of `{content}` blocks holding the exact text, and `renderedRole`. The types
  seen most: `hook_additional_context` (10,073), `total_tokens_reminder` (6,899), `budget_usd`, `environment`,
  `hook_success` (740 of about 80,000), `queued_command`, `silent_turn_reminder`, `deferred_tools_delta`, `date`,
  `skill_listing`, `agent_listing_delta`, `mcp_instructions_delta`, `instructions` (CLAUDE.md and rules) and
  `model`; 41 types in all. Without `rendered` on those versions: `hook_success` (80,017), `async_hook_response`
  (36,982), `deferred_tools_record`, `prompt_snapshot`, `hook_non_blocking_error`, `command_permissions`,
  `hook_system_message` and rarer ones, which the model isn't sent.
- **Requests** (from 2.1.322): an `api-request` entry per request, with `querySource` (`repl_main_thread` 17,089,
  `repl_main_thread:outputStyle:custom` 4,944, `sdk` 2,082, `repl_main_thread:outputStyle:Explanatory` 76) and the
  `shapeHash` of an `api-request-shape` entry, written once per new shape, whose `shape.system` holds the system
  prompt's text blocks and `shape.tools` the full tool definitions. Of 24,093 turns on those versions, all but 93
  have a request since the turn before; 173 requests are retries that got no turn of their own. Other entries
  (`atis-latch`, `last-prompt`, `mode`, `ai-title`, `api-request-route`) often sit between a request and its
  response, and so do pieces the request didn't send: rendered `total_tokens_reminder` attachments and queued
  prompts, which go into the next one.
- **Request blobs:** an `api-request` lists a `keep` count of the previous request's messages and a `tail` of
  `api-request-blob` hashes for what's new; a blob is one message's content (the previous assistant message, hook
  context, instructions, skill bodies, tool results), the same text the transcript holds as messages and rendered
  attachments. Blobs are often absent (no blob for about half the requests that had new tool results), so the
  footprint doesn't read them.
- **Meta user entries** (`isMeta`, 1,405): `text.classify_user_entry` doesn't read these fields, so they're sorted
  by them first: `isCompactSummary`; hook feedback (`hookText` 57, `hookFeedback` 23, `hookKinds` 8);
  skill bodies (`sourceToolUseID` 315, every one naming a `Skill` call, and `invokedSkill` 35); messages from other
  sessions (`origin` 364). The other 652 (local-command output and the like) carry none of them.
- **Not measurable:** thinking blocks are redacted (`display: updates`: near-empty text, large signatures);
  images and `document` blocks have no text size.
- **Bytes per token:** over 6,246 turn-to-turn context deltas, the bytes the turn added (its rendered
  attachments, user content and the previous assistant message, no thinking) divided by its token growth have a
  median of 2.15 (quartiles 1.73-2.43). Thinking's tokens are in the growth but not in the bytes, so the true
  ratio for measured text is somewhat higher; `footprint_bytes_per_token` defaults to 2.5.

## What hooks and permission checks leave behind (A4)

What a transcript records of hooks, blocks and denials, from a read-only survey of the 1,540 live transcripts in all
four environments, subagent transcripts included (2026-12-22, Claude Code up to 2.1.356). The docs call the transcript
format internal; only the bracketed block text below is documented (https://code.claude.com/docs/en/hooks).

- **Hook runs** are `attachment` entries, each with `hookEvent` and `hookName`:

  | `attachment.type` | Count | Other fields used |
  |---|---|---|
  | `hook_success` | 115,629 | `toolUseID`, `command`, `exitCode`, `durationMs` |
  | `async_hook_response` | 37,748 | `exitCode`; no `toolUseID`, `command` or duration |
  | `hook_additional_context` | 14,604 | `toolUseID` |
  | `hook_non_blocking_error` | 711 | `toolUseID`, `command`, `exitCode`, `durationMs`, `stderr` |
  | `hook_system_message` | 221 | `toolUseID`, `content` |
  | `hook_blocking_error` | 60 | `toolUseID`, `blockingError` (an object: `blockingError` is the text, `command` the script) |
  | `hook_cancelled` | 41 | `toolUseID`; all but one also `command`, `durationMs`, `timedOut`, `timeoutMs` |
  | `hook_stopped_continuation` | 31 | `toolUseID`, `message` |

  An async hook writes only its `async_hook_response`; the `hook_success` logged near it is another hook's.
- **Hook names** are `<event>:<tool>` for tool events, `<event>:<source or agent type>` for `SessionStart`, `SessionEnd`
  and `SubagentStart` (which also occur bare), and the bare event for `Stop`, `SubagentStop` and `UserPromptSubmit`.
- **Stop summaries:** a `system` entry with subtype `stop_hook_summary` (3,314) lists every Stop hook run in `hookInfos`
  (`command`, `durationMs`; no command twice). Of the 23,197 runs listed, 15,502 also have an attachment with the
  summary's `toolUseID`; 7,331 don't though others in the summary do; 364 are in summaries with no attachments.
  `failedHookErrorIndexes` (absent in 412) points into `hookErrors`, not `hookInfos`: an item it lists is a failure
  (27), any other is a Stop block's reason (70, in 67 summaries). The 18 summaries with an `agentId` are the ones in
  subagent transcripts.
- **Blocked tool calls** are failed results in one of three shapes:
  - text starting `<HookEvent>:<Tool> hook error: ` (67, all `PreToolUse`); 43 go on with the script,
    `[<command>]: <message>`, and 24 don't name it. No other entry records the script;
  - the bare message, after a `hook_blocking_error` for the same `toolUseID` (8). The other 52 blocking errors are
    `Stop` hooks'; no other event has one;
  - `Permission to use <Tool> denied by plugins …`, with reason code `hook:tool.check` (50).
- **`permissionDecision`** (from 2.1.322) is on the user entry holding the result: `accept` 38,688, `reject` 399, every
  reject a failed result. Rejects by `source`, `reasonType` and `reasonCode`: hooks 117 (`hook:PreToolUse` 67,
  `hook:tool.check` 50), commands needing an approval no one gave 110 (`bashMiss:*`, `subcommands:*`), classifier 84
  (`classifier:auto-mode` 40, `…:unavailable` 44), `user_reject` 52, rules 22 (`rule:*`), safety checks 6, other 8. It
  isn't the hook output field of the same name, whose values are `allow`, `deny`, `ask` and `defer`.
- **`toolDenialKind`** (from 2.1.325) is on every denied result's entry: `user-rejected`, `permission-rule`,
  `automode-blocked` or `automode-unavailable`. It is coarser than the reason codes, but 38 denials have it and no
  `permissionDecision`: 31 `user-rejected` (4 of them `AskUserQuestion`) and 7 `permission-rule` (a mod's own denials).
- **A question's answer isn't a denial.** All 52 `user_reject` decisions are `AskUserQuestion` or `ExitPlanMode` results
  carrying the user's reply. A tool call the user refused has no `permissionDecision`.
- **Denial phrases**, used only when an entry has neither field:

  | The text starts with | Source |
  |---|---|
  | `The user doesn't want to proceed with this tool use` | `user` |
  | `Permission for this action was denied by the Claude Code auto mode classifier` | `classifier` |
  | `The server-side auto mode classifier` | `classifier` |
  | `Permission for this action has been denied. Reason: ` | `classifier` |
  | `Permission for this tool use was denied` | `other` |
  | `Permission to use ` … ` has been denied` | `other` |

A sample of 25 results these rules pick out, across every kind and source, were all real blocks or denials.

## Schema versioning

`session_index/sql/schema.sql` is the current schema. A new, empty database gets it
whole and is stamped with the latest `PRAGMA user_version`. Existing databases move
forward through `schema.STEPS`, one ordered list of `.sql` files
(`session_index/sql/migrations/NNNN_<name>.sql`) and Python functions (for data
rewrites that need config or the filesystem, such as step 14's short-id move). Each
step commits together with its `user_version` bump, so a step that fails or defers
leaves the version unchanged and runs again on the next writer connect. Steps 1-13
replay the schema's git history (source_env through the N8 friction columns). Step
14 is the short-id rewrite, step 15 adds `archive_files` (A1), and step 16 adds
`format_observations` and `format_reviews` (A5), step 17 adds `session_subagents` (A2), step 18 `session_turns` and
`session_footprint` (A3), and step 19 `session_hooks` and `session_guardrails` (A4; like 16, steps 17-19 don't defer). Steps 14 and 15 defer when another
writer holds the lock; step 16 doesn't, since a pass run without its tables would stamp
sessions `parser_version` 16 with nothing observed. A
database from before A0 has `user_version` 0, and the one-time bootstrap
(`schema.infer_version`) places it by checking, in order, which steps' tables and
columns it already has: before A0 every connect applied every missing change, so a
real DB always holds a prefix of the list. Only writers (`SessionIndexer.connect`)
migrate. Each pass takes the write lock (`BEGIN IMMEDIATE`) before reading
`user_version`, so concurrent writers (the LaunchAgent and the SessionEnd hook) can't
move it backwards. A DB that isn't a prefix of the history (later columns present,
earlier ones missing) fails with an error naming the steps. A version newer than the
release knows prints a warning and is left alone. `SessionSearch` and the other read
paths never change the schema; a read against a DB older than the columns its
queries use fails until the next writer connect, as it did before A0.
`tests/fixtures/pre_a0_schemas/` keeps a fresh-install schema from every pre-A0
schema state, and `tests/test_schema_migrations.py` checks that each one upgrades to
the same tables, columns and indexes as a fresh install (column order differs:
`ALTER TABLE ADD COLUMN` appends). `PARSER_VERSION` re-parses are separate: they're
about transcript parsing, not schema. A schema change now means a new step and an
edit to `schema.sql`, never an edit to an existing step.

## Core entities (persisted, each with a table)

### Session — `sessions`, PK `session_id`

The aggregate root. One row per JSONL file.

| Field | What it is |
|---|---|
| `session_id` | Natural key = the JSONL filename stem. **Assumed globally unique across every configured `projects_dir`.** Nothing qualifies it by environment — a same-named file in two environments would collide and overwrite. Not currently a known problem, but it's a load-bearing, unenforced assumption. |
| `project` / `project_name` | The raw, often path-mangled JSONL parent-directory name, and the older substring-derived friendly label (still computed the same way as before F5; kept for back-compat and because `project` is still how a session is physically found on disk). Superseded for grouping/display purposes by `project_id` below — see **Project**. |
| `project_id` | F5, fixes B6/G6: the lowercased full path of the cwd's git root (else of the cwd) — a merge key, FK (unenforced, like all child-table FKs here) to `projects.project_id`. NULL when no entry in the file carried a `cwd`. |
| `cwd`, `git_branch`, `cc_version`, `entrypoint` | F5: `cwd` and `cc_version` are the most-common value seen across the file's entries (they almost never change mid-session); `git_branch` is the *last-seen* value (this one does change, e.g. on `git checkout`); `entrypoint` is most-common too. All four come from per-entry JSONL fields (`cwd`, `gitBranch`, `version`, `entrypoint`), not session-level fields. |
| `title` / `title_display` | Auto- or user-derived label. `title_display` is latest-custom-title-wins; falls back to a compaction summary, then a heuristically-picked first user prompt. |
| `file_path`, `file_size`, `file_hash` | Identity/change-detection for the source file. `file_hash` = `md5(size:mtime)` — shallow by design (fast backfill). |
| `parser_version` | Stamped with the indexer's `PARSER_VERSION` constant on every (re)parse. `backfill_all`/`index_incremental` re-parse a row when its hash changed, when the transcript was moved (the recorded `file_path` no longer exists and the file now sits elsewhere: a rename keeps size+mtime, so the hash misses it), **or** when `parser_version < PARSER_VERSION` (NULL counts as stale) — this is what lets a parser-logic fix reach existing rows without requiring `file_hash` to change (closes the gap in old roadmap item B9; carries out invariant 2 below). `sessions index --force` bypasses both checks and re-parses everything. `PARSER_VERSION` 15 was bumped for an indexer-side change (full-path `project_id`, see **Project**), not a `scan_transcript` one. Like every bump it only reaches rows whose transcript still exists or is archived (invariant 2); frozen rows get the new id from the transcript-free migration described under **Project**. |
| `source_env` | Which configured `projects_dir` this file was found under — see **Environment**. |
| `start_time`, `end_time`, `duration_minutes` | Wall-clock span of the transcript. |
| `active_minutes`, `active_days` | F4, fixes B5: `active_minutes` sums gaps between consecutive timestamped entries, excluding any gap over `idle_gap_minutes` (config, default 15) entirely -- not capping it, dropping it. N5: `active_minutes` is now the sum of the per-local-day breakdown below (**Activity by day**), so the session-level total and the per-day rows never drift apart from independent rounding. `active_days` counts distinct **local** calendar dates with activity (timestamps are UTC in the JSONL; converted via `datetime.astimezone()`, which uses the indexing machine's local timezone). `duration_minutes` is kept as the wall-clock span but is no longer the "time spent" figure.|
| `exchange_count` | F6, fixes B10: count of real user turns -- `user` entries `text.py` classifies as `REAL` or `SLASH_COMMAND` (so tool-result-only entries, harness noise, skill bodies, interrupts and compaction summaries don't count as a "turn"). |
| `message_count` | F6: the raw count `exchange_count` used to be -- every `user`+`assistant` JSONL entry, noise and tool-result entries included. Kept because it's still useful as "how much happened," distinct from "how many real turns." |
| `model`, `has_compaction`, `compaction_count` | F6, fixes B7: `model` is now the most-used *non-synthetic* model by message count (falls back to the most-used model overall if every model seen was synthetic -- see **Model usage** below), not whichever model the first assistant entry happened to use. `has_compaction`/`compaction_count` are whether compaction was ever detected (F3: either a legacy `type:"summary"` entry, or the current `type:"system", subtype:"compact_boundary"` marker) and how many times. |
| `client`, `tags` | Optional labels — see **Client** and **Tag** below. `client` is still always NULL until `config.clients` is populated. `tags` (F7, fixes B7): the old `>>> NAME ...... [tags]` title convention still wins when present; when it's absent, `tags` is auto-derived from the skills/slash-commands used in the session (`session_skills.skill_name`, leading `/` stripped, sorted, comma-joined) -- so it's no longer always NULL. |
| `machine` | F7, fixes B7: `socket.gethostname()` of the indexing machine, written on every (re)parse. Pre-F7, this column existed in some live databases (an older version or another tool wrote it) but nothing in this codebase's schema or parser wrote or read it -- F7 makes it a real, current field, useful mainly if a `sessions.db` is synced between machines. |
| `is_automated` | N6, fixes G5: true for a scratch/plugin-test run (`cwd` under `/private/tmp` or `/tmp`), an SDK/headless invocation (`entrypoint == "sdk-cli"` -- the only two values seen across ~500 sampled real session files are `"cli"` and `"sdk-cli"`; there's no separate `-p`/print-mode marker, so `"sdk-cli"` is taken to cover both), a near-empty session (`exchange_count <= 1` and no files touched), or a project listed in config's `exclude_projects`. `recent`/`find`/`analytics` exclude these by default, as do search, `files <path>`, `resume` and the other reporting commands; `--include-automated` shows them. |
| `interrupts`, `tool_errors`, `ask_user_questions`, `corrections` | N8, friction signals: per-session counts, re-derived on every parse (`PARSER_VERSION` 14); NULL, not 0, on a row not parsed since N8 (including one frozen because its transcript is gone -- invariant 2). `interrupts` = `interrupt` rows in **Ordered event log** (a `user` entry starting `[Request interrupted by user`; a tool result that only quotes that text doesn't count). `tool_errors` = `tool_result` blocks with `is_error: true` -- the `error` events minus `api_error`, plus the `hook_block` and `denied` ones (A4). A user rejecting a tool call is one of these (its result is `is_error: true`), and usually also an interrupt, via the separate `[Request interrupted by user for tool use]` entry that follows (both shapes sampled from real transcripts, Dec 2026). `ask_user_questions` = `AskUserQuestion` tool_use blocks. `corrections` = real user turns (`REAL`, not slash commands) containing any `config.correction_patterns` phrase, as a case-insensitive substring; a config change reaches existing rows only on re-parse (`sessions index --force`). `sessions friction [--by project\|skill] [--days N]` (`SessionSearch.friction()`) counts, per bucket, the sessions with at least one of each; it leaves out NULL (unmeasured) rows, excludes automated sessions by default, and `--by skill` joins through **Skill**, so a session counts once per skill it used. |
| `indexed_at`, `last_modified` | Bookkeeping, not domain facts. |

A Session has several derived one-to-many relationships, all keyed by `session_id`
with no enforced FK (foreign keys are off, so `ON DELETE CASCADE` never fires either), plus one many-to-one relationship
(via `project_id`, F5). Since A2 the `session_id` of Tool, Agent, Skill, Model usage, Files touched, Activity by
day, Ordered event and SessionContent is an owner key, a session's or a child's (**Subagent**); Topic and Subagent
rows always hold a session id:

- **1 → many Topic**
- **1 → many Tool**
- **1 → many Agent**
- **1 → many Skill**
- **1 → many Model usage** (F6, one row per distinct model actually used)
- **1 → many Files touched** (N2, one row per distinct path+op)
- **1 → many Activity by day** (N5, one row per local calendar date with active time)
- **1 → many Ordered event** (N7, one row per event-producing transcript entry, in order)
- **1 → many Hook run** and **1 → many Guardrail hit** (A4, in order)
- **1 → 1 SessionContent** (its FTS projection)
- **1 → many Subagent** (A2, one row per indexed child transcript)
- **many → 1 Project** (NULL when no entry in the file carried a `cwd`)

### Topic — `session_topics`, PK `id` (autoincrement), FK `session_id`

An append-only timeline entry: something worth remembering happened at a point in the
session. Not a summary of the whole session — a point-in-time marker.

- `topic` (≤120 chars), `captured_at`, `exchange_number` (nullable; for hook rows, the
  session's real-turn count at capture, the same unit as `sessions.exchange_count`;
  hook rows written before v1.0.1 hold a raw user-line count instead), `source`
- `source` is the real type discriminator, an open string enum with five known values:
  `hook_periodic` (every 10 real user turns, live), `hook_precompact` (just before context is
  cut; last real prompt), `hook_postcompact` (just after, from the hook payload's
  `compact_summary`), `hook_session_end` (final capture), `compaction_summary` (pulled from the
  transcript during indexing: legacy `type: summary` entries and user entries flagged
  `isCompactSummary`, the continuation text written after a compaction).
- **Lifecycle differs from every other child table.** Tool and Agent rows are fully
  replaced on each re-index. Topic rows from the four `hook_*` sources are *never*
  deleted or regenerated by the indexer — they're the one thing a re-index cannot
  reconstruct, because they were derived live, from context the hook had and a later
  re-parse doesn't. The indexer only ever *adds* `compaction_summary` topics, and only
  after checking the exact `(session_id, topic, source)` triple doesn't already exist.
- Two independent writers: `SessionIndexer._upsert_session` (compaction_summary only)
  and `topic_capture.py`'s four `handle_*` functions (the hook_* sources). They don't
  coordinate beyond both appending to the same table.

### Tool — `session_tools`, composite PK `(session_id, tool_name)`

A per-session usage count (`use_count`) for one tool name (`Read`, `Bash`, `mcp__basic-memory__bm_search`, …).
Fully replaced (delete-then-reinsert) on every re-index — a **snapshot of final totals**,
not an append log. Derived from `assistant` entries' `tool_use` content blocks.
`tool_name` strings for MCP tools follow `mcp__<server>__<tool>` (or
`mcp__plugin_<plugin>_<server>__<tool>`); there's no separate "MCP server" entity — that
grouping is done at query time by string-splitting `tool_name` (see the Appendix A query
in the roadmap). `sessions analytics`' "By MCP server" section (S2) does exactly that:
the server is everything between `mcp__` and the next `__`, so a plugin server keeps its
whole `plugin_<plugin>_<server>` segment (server names contain single `_` and `-`, so no
finer split is reliable). Non-MCP tool names are left out of that section.

### Agent — `session_agents`, composite PK `(session_id, agent_name)`

Same snapshot-replace semantics as Tool. Records subagent invocations (`invocation_count` per agent): `agent_name` =
`input.subagent_type` on a dispatching `Agent` or `Task` tool_use block (F3 fixes B3 --
the parser now recognizes both tool names, since Claude Code renamed `Task` to `Agent`
sometime in 2026; `Task` is kept for old session files that still use it). A tool_use
with no `subagent_type` in its input defaults to `general-purpose`.

### Skill — `session_skills`, composite PK `(session_id, skill_name, source)`

New in F2. One `use_count` per `(skill_name, source)`. Same snapshot-replace semantics as Tool/Agent -- fully derivable from the
JSONL on every re-parse, no live-only component, so it follows DOMAIN.md invariant 3's
"snapshot" lifecycle rather than Topic's append-only one. `source` is `tool` (from a
`Skill` tool_use block's `input.skill`) or `slash` (from a user entry's `<command-name>`
wrapper, as classified by `session_index/text.py`). `skill_name` for a slash command
includes the leading `/` (e.g. `/ralph-tui-prd`) to keep the two sources visually
distinct even though they overlap conceptually (a skill invoked by name vs. invoked as
a slash command). There is no separate "MCP server" entity for tools, same as before --
that grouping is still done at query time by string-splitting `tool_name`.

### Model usage — `session_models`, composite PK `(session_id, model)`

New in F6, fixes B7 (also serves the roadmap's N4, token/cost -- this table's shape
is shared with it). Snapshot lifecycle, same as Tool/Agent/Skill. One row per
distinct `model` string an assistant entry in the file actually used, with
`messages` (count) and the four usage fields Claude Code's `message.usage` carries
(`input_tokens`, `output_tokens`, `cache_creation_input_tokens`,
`cache_read_input_tokens`), summed. **Deduped by `message.id`:** a streamed
response arrives as several JSONL entries sharing one `message.id`; each repeats
the *final* usage total rather than a partial one (verified against real session
files Dec 2026), so counting every entry would double- or triple-count both
messages and tokens. `_extract_model_usage` keeps only the first entry seen for
each `message.id`. `Session.model` (above) is derived from this table: the
most-used non-synthetic model by message count.

This table backs two capabilities: activity analytics (`Session.model`,
`sessions analytics`) and, since N4, **cost** (`sessions cost`,
`SessionSearch.cost()`). `cost()` sums the four usage columns per project,
model, environment (`source_env`) or day, and computes
`cache_hit_rate = cache_read_input_tokens / (cache_read_input_tokens +
input_tokens)` (NULL when both are 0, e.g. `<synthetic>`). It excludes
automated sessions by default (`--include-automated` opts back in), like
`recent`/`find`/`analytics`/`activity`. Because it reads the deduped rows
above, a streamed response is counted once in the rollup too (regression-
tested in `tests/test_cost_query.py`).

- **Estimated cost is opt-in.** `config.price_table` defaults to `{}`; with
  no entries, `sessions cost` shows tokens and cache-hit-rate only, and the
  `est_cost` column is omitted entirely, not shown as zero. Entries map a
  model name or prefix (longest matching prefix wins, so `claude-sonnet-5`
  covers its dated variants) to USD-per-million-token rates for `input`,
  `output`, `cache_write`, `cache_read`. Rates apply per model, so a
  project/env/day bucket that mixes models is priced model by model. A
  bucket's cost sums only its priced models; models with tokens but no
  price entry are listed as `unpriced_models` (the CLI marks such a bucket
  with `*`, or `n/a` if nothing in it is priced). Prices are never stored
  in the DB -- cost is computed at query time. `sessions analytics` (S2)
  prices its by-environment and by-model sections, plus a period total,
  through the same path (`SessionSearch._add_estimated_cost`) under the
  same opt-in rule; its skill and MCP-server sections carry no cost, since
  a session's tokens can't be split among the several skills or servers it
  used.
- **`--by day` is an approximation, deliberately.** It buckets by the
  session's local start-date (`date(sessions.start_time, 'localtime')`),
  so a session that crosses midnight attributes *all* its tokens to the
  day it started. This differs on purpose from **Activity by day**'s exact
  per-day split of active minutes: `session_models` keeps one aggregate row
  per session+model with no per-message timestamps, so there is nothing to
  split tokens by. Not a bug -- if exact per-day token attribution is ever
  needed, it requires a per-message (or per-day) usage table first.

### Files touched — `session_files`, composite PK `(session_id, path, op)`

New in N2, fixes G2 (serves UC2 -- "when did we last touch X"). Snapshot
lifecycle, same as Tool/Agent/Skill/Model usage. One row per distinct
`(path, op)` pair an assistant entry's `tool_use` blocks reported, where `op`
is the tool name (`Read`, `Edit`, `Write`, `MultiEdit`, `NotebookEdit`) and
`path` is whatever that tool's input gave (`file_path`, or `notebook_path` for
NotebookEdit) -- usually absolute, since that's what these tools are given in
practice. `rel_path` is the same path made relative to the session's resolved
`cwd` (above) when it falls under it, else `NULL`; both are stored and
searched (`LIKE`) so a query matches whichever form the user has in mind.
`count`/`first_ts`/`last_ts` tally repeat touches. Grep/Glob path arguments
are deliberately *not* recorded here -- a search root isn't a file "touched",
and treating it as one would make "files touched" mean something closer to
"directories searched," which isn't what UC2 asks. `sessions files <substr>`
and `sessions find --file <substr>` both query this table (substring match on
`path` or `rel_path`); `sessions files --session <id>` lists one session's
full file history.

### Activity by day — `session_activity`, composite PK `(session_id, local_date)`

New in N5, serves UC3 ("what have I been working on," generalized from the
roadmap's FreshBooks-specific framing -- not everyone using this fork bills
a client). Snapshot lifecycle, same as the other derived per-session tables.
One row per local calendar date the session had any active (non-idle) time
on, with that date's `active_minutes`. A gap that crosses local midnight is
split proportionally between the two days
(`parsing._split_gap_across_days`) rather than attributed whole to
either one. `sessions.active_minutes` (F4) is now defined as the sum of
this breakdown, so the session-level total and the per-day rows can never
drift apart from independent rounding. `SessionSearch.activity()` groups
these rows by day and/or project, summing minutes and carrying each
bucket's `session_ids` as evidence (traceable via `sessions resume`/
`sessions context`). The CLI command is `sessions activity`, not
`sessions timesheet` as the roadmap first named it -- the capability itself
(and its `--format table|csv|json|md` output) stays neutral; a
`--format freshbooks` convenience export (Date, duration HH:MM,
client/project, description, with real CSV quoting) is the one
billing-shaped opt-in on top.

### Ordered event log — `session_events`, composite PK `(session_id, seq)`

New in N7 (serves UC4 -- "did I do X before Y"). Snapshot lifecycle, same as
the other derived per-session tables: every row is rederivable from the
transcript, so unlike Topic's `hook_*` rows there's nothing a re-index could
lose. Where the tables above are per-session *totals*, this one keeps
*order*: one row per transcript entry (or per `tool_use`/failing
`tool_result` block within one) that counts as an event, with `seq` a plain
0-based counter in transcript order. `ts` is the entry's timestamp; it
often ties between rows, which is why `seq`, not `ts`, is the order.
`kind` is one of:

| `kind` | From | `name` | `detail` |
|---|---|---|---|
| `user` | a `user` entry `text.py` classifies `REAL` | NULL | the cleaned prompt |
| `slash` | a `user` entry classified `SLASH_COMMAND` | the command, with `/` | its args |
| `interrupt` | a `user` entry classified `INTERRUPT` | NULL | the marker text |
| `tool` | an assistant `tool_use` block not covered below | tool name | first of `file_path`/`notebook_path`/`command`/`pattern`/`url`/`query`/`description` in its input |
| `agent` | an `Agent`/`Task` `tool_use` | `subagent_type` (default `general-purpose`, as in **Agent**) | its `description` |
| `skill` | a `Skill` `tool_use` with `input.skill` | the skill | its `args` |
| `compact` | a `compact_boundary` system entry or legacy `type:"summary"` entry | `compactMetadata.trigger` (`manual`/`auto`), else NULL | NULL |
| `error` | a `tool_result` block with `is_error: true` that is no guardrail hit, or an assistant entry with `isApiErrorMessage` | the failing tool's name (looked up by `tool_use_id`), or `api_error` | the error text |
| `hook_block` | a failed `tool_result` a hook blocked (A4, **Guardrail hit**) | the hook name | the result text |
| `denied` | a failed `tool_result` a permission check denied (A4, **Guardrail hit**) | the tool's name | the result text |

`detail` is capped at 100 chars -- a hint, not a transcript copy.
Successful tool results, harness noise, skill bodies and compaction-summary
user entries produce no row. `kind='tool'` deliberately excludes Agent/Skill
calls, so "the first N tool calls" means first N ordinary tool calls.
`SessionSearch.first_tool_audit()` backs `sessions audit first-tool --match
<substr> [--within N] [--before-edit] [--project ...]`: sessions with at
least one `tool` row where no `tool` row among the first N has a `name`
containing `<substr>`. `--before-edit` narrows the window to `tool` rows
before the session's first `Edit`/`Write`/`MultiEdit`/`NotebookEdit` (the
same edit tools **Files touched** records) and skips sessions that never
edited. Sessions with no `tool` rows -- including any not re-parsed since
N7 -- are never listed.

`SessionSearch.memory_report()` backs `sessions report memory [--days N]
[--within K] [--include-automated]` (N9): per session with `tool` rows,
the total `tool` rows, how many have a `name` containing `basic-memory`
(real names are `mcp__basic-memory__<fn>`; the substring deliberately
excludes other servers' memory tools, e.g. oh-my-claudecode's
`project_memory_*`), and how many of those fall among the session's
first K `tool` rows -- the same window as `audit first-tool`. The window
filters on a session's last activity (`end_time`, else `start_time`), not
its start, against a UTC cutoff -- the rule every period flag shares. Failed calls (`error`, `hook_block` and `denied` rows) and `/basic-memory:*` slash
commands aren't counted. **No token estimate:** the roadmap asked for one
"where attributable" from tool-result size, but nothing stored records it:
successful results produce no event, `detail` is a 100-char input hint,
and **Model usage** is per session+model, not per call. An estimate would
need a raw-JSONL re-read of every session in the window, so the report
doesn't offer one.

Known gap (found while sampling real transcripts, Dec 2026, not introduced
here): some slash commands -- built-in/local ones like `/config` or `/mcp` --
are logged as `type:"system", subtype:"local_command"` entries carrying the
`<command-name>` wrapper, not as `user` entries. Neither `slash` events nor
**Skill**'s `source='slash'` rows pick these up today; both follow the same
`user`-entry rule.

### Project — `projects`, PK `project_id`

New in F5, fixes B6/G6. Promoted from a derived label to a real entity, at the
user's explicit choice (the alternative considered was keeping it a label and just
improving the name heuristic). Identity is `project_id`: the lowercased **full path**
of the enclosing git repository's root when `cwd` still exists on the indexing
machine and a `.git` is found by walking up from it, otherwise of `cwd` itself.
This makes identity robust to the raw `project` JSONL-parent-directory name being
path-mangled or differing across environments, and merges case-only variants
(`/w/Time-Tracking` and `/w/time-tracking` both resolve to
`project_id = "/w/time-tracking"`). Until fix-session-accounting (Dec 2026) the key
was only the lowercased last segment, which merged unrelated repos with the same
folder name (`/x/clientA/api` and `/x/clientB/api`); those are now two projects.
Existing rows reach the new ids two ways, because `PARSER_VERSION` 15 only
re-parses rows whose transcript still exists (Claude Code deletes transcripts after
about 30 days, leaving frozen rows -- invariant 2). Migration step 14
(`full_path_project_ids` in `schema.py`, see **Schema versioning**) runs once from
`SessionIndexer.connect()`, the one entry point every writer (`sessions index`, the
LaunchAgent, the SessionEnd hook) goes through. It rewrites every row whose
`project_id` doesn't start with `/` from its stored `sessions.cwd`, needing no
transcript, then upserts the `projects` rows (`first_seen` = the earliest
`start_time` of their sessions) and prunes. If another writer holds the lock past
`migration_timeout`, it rolls back and runs on a later connect. Once it has
committed, nothing checks for short ids again (until A0 a `SELECT 1 ... LIMIT 1`
ran on every connect). Read-only commands never open the indexer for writing, so
they see the new ids only after the next write.

**A gone `cwd` keeps its project.** When `cwd` no longer exists (repo moved or
deleted, DB synced from another machine) the git walk can't run, so
`resolve_project_identity(cwd, known_id)` takes the id already stored on the
session as a hint. The root becomes the ancestor of `cwd` whose lowercased path
equals a full-path hint, or whose lowercased display name equals an old short hint
(the short id *was* the git root's display name): `app` with `/w/app/frontend`
gives `/w/app`. With no match the root is `cwd`. Re-parses pass the stored id too,
so `index --force` on a moved repo doesn't drop from `/w/app` to `/w/app/frontend`.

A `config.project_names` entry still overrides the computed `name`, checked first
by the raw directory name (back-compat with pre-F5 config), then by the full-path
`project_id`, then by the old short key (the lowercased display name, back-compat
with config written for short ids). Path-like keys (starting with `/`) are
lowercased when config is loaded, so they can be written in natural case.

Known trade-offs, accepted: same-named projects under different parents share a
label unless a `project_names` override tells them apart; lowercasing merges paths
that differ only in case, which are distinct directories on case-sensitive (Linux)
filesystems; symlinks aren't resolved, so one repo reached by two paths is two
projects.

- `name`: display name: the root's last path segment, hyphens/underscores rendered
  as spaces (`/` for the filesystem root), unless overridden. **Last write wins:** every (re)index of any session
  in the project rewrites it, so after a `project_names` change it settles once
  those sessions are re-parsed. Two projects with the same folder name share a
  display name, so reports show two rows with the same label; key a
  `project_names` override by the full-path `project_id` to tell them apart.
- `first_seen`, `last_seen`: bookkeeping, updated on every session that resolves to
  this `project_id`.
- **Lifecycle differs from every session-child table above.** `projects` isn't a
  child of one session replaced wholesale on that session's re-index -- it's a
  shared dimension row that many sessions point into. `_upsert_project` does a
  plain insert-or-update: created the first time any session resolves to a given
  `project_id`, then only ever has `name`/`last_seen` refreshed. A re-index never
  deletes it. At the end of every `backfill_all`/`index_incremental` pass
  (`_prune_projects`) and in the short-id migration step, `schema.delete_orphan_projects`
  deletes rows that no session's `project_id` points at any more (for example the
  short-id rows left when ids became full paths). Nothing else
  references a `projects` row, so an unreferenced one only carries a name and
  `first_seen`/`last_seen`; it is recreated if a session resolves to it again.
  (Through D1 these rows were never deleted.)
- Resolving `project_id` requires filesystem access (the git-root walk); it's a
  lightweight exception to DOMAIN.md invariant 4 -- it doesn't read transcript
  *format*, only an already-extracted `cwd` string, and gracefully degrades to a
  pure-string fallback when the path doesn't exist (true for every test fixture,
  and for a session indexed from a machine other than the one it was recorded on).
- `sessions find --project .` / `sessions analytics --project .` resolve `.` to the
  current shell's own `project_id` via the same `resolve_project_identity` helper,
  then filter on `project_id` exactly (not the substring match `--project <text>`
  uses) -- a resolved identity like `"/users/me/work/claude-session-index"` would
  rarely be a substring of the shorter, differently-heuristic `project_name`.
  `--project <text>` matches a substring of `project_name`, the raw `project`
  folder, or this table's `name`, so a label copied from a report works as input.
- Per-project reports (`sessions analytics`' by-project section, `activity --by
  project`, `cost --by project`, `friction --by project`) group by
  `COALESCE(project_id, project_name)` and label each bucket with `projects.name`,
  else the last path segment of `project_id` (never the full path, which would put
  home directories into exports), else `project_name`, so two raw folders that
  resolve to one `project_id` are one bucket.

### SessionContent — FTS5 virtual table `session_content`

Not modeled as a domain entity with its own identity — it's a search-optimized
projection, rebuilt on every re-index, queried only through FTS5 `MATCH`, never read
as a record. Through v0.5.0 it held one row per `session_id`, built only from the
first 50 user-message text blocks (capped at 100K chars) -- Claude's own replies
weren't searchable at all (G1). N1 changed the shape to one row per
`(session_id, role)`, `role` in `{"user", "assistant", "summary"}`:
- `user`: unchanged -- first 50 cleaned user-message blocks, capped at 100K chars.
- `assistant`: Claude's reply text blocks only (`tool_use`/`thinking` blocks
  excluded by `text.extract_text_from_content`'s existing `type == "text"` filter --
  no new parsing-boundary code needed). Deduped by `message.id` so a streamed
  duplicate chunk isn't indexed twice. Capped at `assistant_text_cap_chars`
  (default 200K, configurable) -- but unlike the `user` role, truncation keeps the
  *end* of the text, not the start: recent exchanges matter more than the opening of
  a long session.
- `summary`: full compaction-summary text (the same `summaries` list F3 already
  collects for the `compaction_summary` topic preview), not capped.
`SessionSearch.search()` matches across every role by default; `mine=True` /
`claude=True` narrow to `user` / `assistant` only (`summary` is only reachable from
the unscoped search). One result per session: the best-ranked matching role wins,
reported back as `matched_in` so the CLI can tag the snippet with where it matched.

### Subagent — `session_subagents`, PK `agent_key`

New in A2 (schema step 17). One row per indexed subagent transcript (a *child*) of an indexed session; harness
agents and orphan folders aren't indexed (**Subagent transcripts** above). `agent_key` is
`<session_id>/<agent_id>`: neither id holds a `/`, so the key is unique and names its session.

| Field | What it is |
|---|---|
| `agent_key`, `session_id`, `agent_id` | The child key, its session (indexed), and the file's agent id. |
| `parent_agent_id` | The agent that started a nested child (`meta.parentAgentId`); NULL for a direct child of the session. |
| `agent_type`, `description` | From the metadata when it has them, else from the parent's call: the call whose `toolUseResult.agentId` is the child's id, else the one `meta.toolUseId` names. A `Skill` call gives `skill:<skill>` and its `args`. NULL when nothing links it. |
| `team_name` | `meta.teamName`, for a team's teammate. |
| `prompt` | The cleaned text of the first `user` entry, cut to 300 characters. |
| `start_time`, `end_time`, `active_minutes`, `interrupts`, `tool_errors`, `ask_user_questions`, `model`, `cc_version` | As on **Session**, from the same `scan_transcript` facts and idle-gap setting. |
| `ended` | `stopped` (`meta.stoppedByUser`), else `failed` (the parent's result is an error), else `finished` (`meta.finished`, or a result that reports the work rather than a launch), else `not observed`; `unreadable` for a file that couldn't be read and had no earlier row. |
| `file_path`, `file_size`, `mtime_ns`, `file_hash` | The child file and its change check: size and mtime, so an unchanged pass reads no contents. `file_hash` is NULL for an unreadable child. |
| `parser_version`, `indexed_at` | As on **Session**. |

**Owner key.** A child's tools, agents, skills, models, files touched, activity by day, events and search text go
in the same per-session tables as a session's, with `agent_key` in their `session_id` column. That column holds
an *owner key*: a session id or a child key. A query that joins `sessions` drops children by itself; one that
reads a per-session table alone must say `session_id IN (SELECT session_id FROM sessions)`, or opt in through
`--agents`, which reads each row's owner session through `session_subagents`. The tables' `FOREIGN KEY …
REFERENCES sessions` declarations are violated by design, so foreign keys stay off (`connect()` never sets
`PRAGMA foreign_keys`, and a test checks it). Children never count as sessions or time.

Lifecycle: snapshot per row (invariant 3), re-parsed with its session as one unit and in one transaction: a new
or changed child file, or an older `parser_version`, re-parses the session and all its children. A child whose
file is gone keeps its row and facts; a session rebuilt from its archive copy rebuilds its children from theirs.
Rows are never deleted. To go back to a release without A2, drop the table and run `DELETE FROM <table> WHERE
session_id LIKE '%/%'` on each per-session table.

### Turn — `session_turns`, PK `(session_id, turn)`

New in A3 (schema step 18). One row per API call of a session or child (its owner key, as on **Subagent**): each
distinct assistant message id with a `usage`, numbered 1, 2, … in transcript order. Streamed entries of one message
count once; `<synthetic>` messages aren't turns.

| Field | What it is |
|---|---|
| `turn`, `ts`, `model` | The turn's number, its first entry's time, and the model. |
| `input_tokens`, `cache_read_tokens`, `cache_creation_tokens`, `output_tokens` | The message's `usage`. The first three sum to the turn's *context size*, which isn't stored. |

A turn smaller than the one before is a drop (a compaction or the like); `sessions footprint` starts a new segment
there.

### Footprint piece — `session_footprint`, PK `(session_id, seq)`

New in A3 (schema step 18). One row per thing the model was sent (**What the model is sent** above), in
transcript order (`seq`, from 0), with the turn it first went into: the first turn after the first `api-request`
after it, or, in a transcript with no requests, the first turn after it. A piece after the last turn isn't
recorded. `size` is the UTF-8 length of the raw transcript text, measured before F1's search-text cleaning, so
wrappers count. Indexed on `(kind, name)` for `sessions footprint --by`.

| `kind` | What it is | `name` |
|---|---|---|
| `system` | The system prompt, at the first turn sent with a request shape, and again when it changes | none |
| `tool_def` | One tool definition, at the first shape; later shapes add only new or changed tools | the tool |
| `prompt` | A real user prompt, a slash command or an interrupt marker | none |
| `tool_result` | A tool result | the tool its call named |
| `mcp_result` | The result of an `mcp__` tool | the tool |
| `skill` | A skill body: a meta entry with `invokedSkill` or `sourceToolUseID`, or user text `text.classify_user_entry` sorts as one | the skill, when the transcript names it |
| `reminder` | A rendered non-hook attachment, or a `<system-reminder>` block cut out of user or tool-result text | the attachment type, or `inline` |
| `hook` | Hook feedback (`hookText`, `hookKinds`, `hookFeedback`) or a rendered `hook_*` attachment | the hook event |
| `compaction` | A compaction summary | none |
| `assistant` | One assistant message's text and tool calls, sent with the next turn | none |
| `other` | Other harness text: local-command output, task notifications, messages from other sessions (`origin`) | none |

A meta user entry is sorted by its fields first (compaction, hook, skill, other), then by its text through
`text.classify_user_entry`. Thinking, images, `document` blocks and attachments without `rendered` aren't measured.

**The estimate.** Tokens are bytes over config `footprint_bytes_per_token` (default 2.5; the survey's median is
2.15), computed when read, never stored, and rounded once per total, half up. Every estimated column is marked `~`.
A turn's *unexplained growth* is its growth in context size minus the estimate of its pieces: thinking, images, and
in transcripts without request shapes (before 2.1.322) the system prompt and tool definitions. A piece counts once,
at the turn it was added, though every later request resends it until a compaction drops it.

Lifecycle: snapshot per owner, like **Ordered event**: `write_snapshots` deletes and re-inserts both tables'
rows inside the session's upsert. `footprint_shape.measure` builds them (a pure pass, invariant 4). To go back to
a release without A3, drop both tables and set `PRAGMA user_version = 17`.

### Hook run — `session_hooks`, PK `(session_id, seq)`

New in A4 (schema step 19). One row per hook run a transcript records (**What hooks and permission checks leave
behind** above), in transcript order (`seq`, from 0): `ts`, `hook_event`, `hook_name`, `tool_use_id` (the tool call or
turn it belongs to), `outcome`, `command`, `exit_code`, `duration_ms`, and a `message` of up to 500 characters that
explains the outcome. Indexed on `hook_name`.

| `outcome` | From | `message` |
|---|---|---|
| `ran` | `hook_success`, `async_hook_response`, or a hook only its Stop summary lists | none |
| `context` | `hook_additional_context` | none (its size is a `hook` footprint piece) |
| `message` | `hook_system_message` | the message |
| `blocked` | `hook_blocking_error`, or a Stop summary's block reason with no such attachment | the reason |
| `error` | `hook_non_blocking_error`, or a Stop summary's failure with no such attachment | `stderr` |
| `cancelled` | `hook_cancelled` | `timed out after N ms`, when it did |
| `stopped` | `hook_stopped_continuation`, or a Stop summary's `preventedContinuation` with no such attachment | the message |

One hook can leave several rows for one call (it ran, and it added context), and the transcript doesn't say which
belong together. So reports count *runs* as `ran`, `error` and `cancelled` rows only.

### Guardrail hit — `session_guardrails`, PK `(session_id, seq)`

New in A4 (schema step 19). One row per tool call a hook blocked or a permission check denied, and per turn end a Stop
hook blocked, in transcript order (`seq`, from 0). `event_seq` is its result's row in **Ordered event**, NULL for a
Stop block, which has no event. Also `ts`, `kind`, `tool` (NULL for a Stop block) and a `message` of up to 500
characters.

| `kind` | What it is | Its own columns |
|---|---|---|
| `hook_block` | A hook stopped it | `hook_name` (`PreToolUse:Bash`, `Stop`), or the reason code when nothing else names the hook (`hook:tool.check`, a plugin's permission hook); `command`, the script, NULL when the transcript doesn't name it |
| `denied` | A permission check stopped it | `source`: `user`, `classifier`, `rule`, `unapproved` (it needed an approval no one gave), `safety`, `mode` or `other` |

`followed_by` is what the user did before the next tool call of a later message: `interrupt`, `correction` (a prompt
with a `correction_patterns` phrase, or that phrase in a rejection's own reply) or NULL. It is a sign that a hit
misled the agent, not proof. An answer to `AskUserQuestion` or `ExitPlanMode` isn't a hit, though the transcript
marks it as a failed result.

The hits are found after the scan (`hook_shape.guardrails`), and `hook_shape.relabel` then turns their `error` events
into `hook_block` or `denied`. The friction counts are taken first, so `tool_errors` still counts every failed result.
If the two walks count different numbers of failed results, the events stay `error`, the hits have no `event_seq`, and
one warning names the transcript.

Lifecycle of both: snapshot per owner, like **Ordered event**. `sessions hooks` and `sessions postmortem` read them. To
go back to a release without A4, drop both tables, set `PRAGMA user_version = 18` and run `sessions index --force`.

### Archived file — `archive_files`, PK `source_path`

New in A1 (serves UC7), schema step 15. One row per source file the raw archive
holds a copy of: a session's transcript, and each regular file under its
`<session_id>/` sidecar folder (`subagents/`, `tool-results/`, whatever Claude Code
adds later; symlinks and special files are skipped). The per-project `memory/`
folder isn't session data and isn't copied. Each copy is a byte-exact gzip (level 6)
under `archive_dir` (default `~/.session-index/archive`):
`<env>-<hash8>/<project-dir>/<session_id>.jsonl.gz` for the transcript and
`<env>-<hash8>/<project-dir>/<session_id>/<relative path>.gz` for a sidecar file,
where `<env>` is the **Environment** name and `<hash8>` the first 8 hex digits of the
SHA-256 of the projects-dir path, so two projects dirs never share a folder. Folders
are 0700, files 0600. Source files are only ever opened for reading.

| Field | What it is |
|---|---|
| `source_path` | The absolute source path; for a transcript, the same string as `sessions.file_path`. |
| `session_id`, `source_env` | As on **Session** (`source_env` is the projects-dir path). Indexed together; sessions are keyed by the pair here, so the same id in two environments has two sets of copies. |
| `is_transcript` | 1 for the session's `.jsonl`, 0 for a sidecar file. |
| `archive_path` (UNIQUE), `archive_ino` | The copy's path relative to `archive_dir` (so moving the folder doesn't strand the rows), and its inode. A copy that is missing, has another inode, or is shorter than `compressed_size` gets a full copy on the next sweep. |
| `source_size`, `source_mtime_ns` | The bytes actually copied, and the source's mtime when they were. Unchanged size and mtime means nothing to do. |
| `sha256` | A hash chain over the copy's gzip members: H₁ = sha256(d₁), Hₖ = sha256(Hₖ₋₁ ‖ sha256(dₖ)), lowercase hex. For a one-member copy it is the plain SHA-256 of the file. |
| `members` | gzip members in the copy. A grown `.jsonl` (subagent transcripts included) gets its new bytes appended as one more member; past 64 the copy is recompressed as one. |
| `tail_offset`, `tail_sha256` | Where the last 4 KB copied start, and their hash: a grown `.jsonl` whose tail still matches is appended to; one whose tail changed was rewritten and gets a full copy. |
| `compressed_size` | The copy's valid length. Bytes past it are an unfinished append, which every reader ignores and the next append truncates. |
| `archived_at` | When the row was last written. |

Lifecycle: its own kind (invariant 3). Rows are written by copying, not by parsing:
each copier holds a per-copy `flock` for its file I/O, takes `BEGIN IMMEDIATE` only
around the row check and update (and, for a full copy, the `os.replace` that lands
it), and lands its work only if the row is still the one it started from. A non-`.jsonl` sidecar file that changed always gets a full copy; a
`.jsonl` now shorter than `source_size` keeps its old copy (`archive status` counts it
as shrunk). A row outlives its source, which is the point, and is deleted only by
opt-in pruning (`archive_keep_days`; `archive_admin.prune`), which removes a session's
copies once every one of its transcripts' sources is gone and its last activity is
older than the cutoff. No foreign key: a hook can archive a session no pass has
indexed yet, and a hook's copier on a DB without the table writes the copy with no
row, which the next pass adds. It joins **Session** on `source_path = file_path` (and
`is_transcript`) for the rebuild, `archive status` and pruning; no read query joins
it, so `find`, `recent`, `resume` and `context` still run on an unmigrated DB.

Who copies: every index pass, in its per-file step (`archive.sweep_session`, for the
transcript and its sidecar folder), and a detached background copier
(`archive_spawn.py`) that the SessionEnd hook (transcript and sidecars, before its
topic and re-index) and the PreCompact hook (transcript only) start and don't wait
for. Copier failures go to `<archive_dir>/.copy-errors.log` (last 200 lines), which
`sessions archive status` reports; `sessions archive verify` re-checks every copy
against its chain and its unchanged source.

### Format observation — `format_observations`, unique on `(kind, value, ifnull(cc_version, ''))`

New in A5 (the format-drift canary), schema step 16. One row per transcript-format
value per Claude Code version it was seen in. Each parse's entries go through
`format_shape.observe` (a pure pass, invariant 4), and `format_canary.record` writes
what it returns in the same transaction as the session's rows. Parser version 16 is
the first to record them, so the upgrade re-parses every source and archive copy once.

| Field | What it is |
|---|---|
| `kind`, `value` | `type` (an entry's `type`, or `(missing)` when that isn't a non-empty string), `subtype` (`system/<subtype>`, `attachment/<attachment.type>`), `block` (`<entry type>:<block type>`) or `field` (`<type>.<key>`, `<type>.message.<key>`, `<type>.message.usage.<key>`). Nothing deeper. Values are cut at 120 characters, and one transcript yields at most 2,000. |
| `cc_version` | The entry's `version` when it's a non-empty string, else the session's most common version, else NULL (never `""`). |
| `first_seen`, `last_seen` | The earliest and latest time it was seen (the entry's `timestamp`, else the session's start), as ISO strings; NULL while no sighting had a time. |
| `sample_session_id` | The session with the latest sighting, the one least likely to have been rotated away, so `sessions context <sample>` still works. |

Lifecycle: accumulating (invariant 3). A parse updates the matching row or inserts
one: times only widen, a NULL time never replaces a real one, and the sample moves to
a later sighting. No re-index, prune or deleted transcript removes a row. The writes
run under a `SAVEPOINT`: a failed observation write rolls back to it and prints
`Format observations skipped for <id>: <error>` on stderr, and the session's rows
still commit; a failed session write takes its observations with it. No foreign key.
A value is *unknown* when it's recorded, not in the shipped list
(`session_index/format_known.txt`) and not acknowledged; that's computed in Python,
because the list isn't in the DB.

### Format review — `format_reviews`, PK `(kind, value)`

New in A5, schema step 16. One row per acknowledged value: `acked_at`, when `sessions
doctor format --ack` acknowledged it. Keyed without a version, so an acknowledgement
covers the value in every later Claude Code version. Written only by `--ack`;
accumulating, like **Format observation**. Nothing announces new values: Claude Code
shows a SessionEnd hook's output only as a hook error (A5 task 6.2), so `sessions doctor
format` is the report.

## Derived concepts (no table — string fields and config, not entities)

Project was in this category through v0.5.0; F5 promoted it to a real entity (see
**Project** above) at the user's request. These three remain derived labels, *talked
about* as if they were first-class domain objects (by the CLI's `--client`, `--tag`,
by "environment" in conversation), but none has independent identity, a table, or a
lifecycle. Knowing this matters before adding features that assume otherwise (e.g.
"list all clients" has nothing to enumerate beyond grouping existing `client`
strings).

- **Environment.** Not a row — a label derived from `source_env`, which is the absolute
  path to one of the `projects_dirs` configured in `config.py` (explicit config, or
  `~/.claude/projects` plus auto-discovered sibling `~/.claude-*/projects`). Display
  label (`env:personal`, `env:work`, `env:claude`) is computed on the fly by
  `resume.env_label()` (on top of `search_filters.env_name()`) from that path, every time —
  never stored. The archive's folder names (`<env>-<hash8>`) use the same name.
- **Client.** An optional label matched by substring from `config.get_clients()` (a
  flat name list) against a session's early user text or its project name. No
  client table. F7, fixes B7: once `clients` is configured (live config now has
  `["Initech"]`), a session that matches none of them gets `config.get_default_client()`
  ("Personal" by default) instead of staying NULL -- "no match" means "your own
  tooling/non-billable work," not "unknown." With `clients` left empty (the
  pre-F7 default), client-detection isn't attempted at all and `client` stays NULL.
- **Tag.** A comma-joined string. Taken from the legacy `>>> NAME ...... [tags]`
  custom-title convention when a title sets it; otherwise (F7, fixes B7) derived from
  the skill and slash-command names the session used, leading `/` removed, deduplicated
  and sorted. Empty when neither applies. No tag table.

## Relationships at a glance

```
Environment (config path) ──labels──> Session.source_env
Client (config name list) ──labels, 0..1──> Session.client

Project 1 ──* Session         (via Session.project_id; upsert dimension, pruned when unreferenced)
Session 1 ──* Topic           (append-only timeline; hook_* rows survive re-index)
Session 1 ──* Tool            (snapshot, replaced on re-index)
Session 1 ──* Agent           (snapshot, replaced on re-index)
Session 1 ──* Skill           (snapshot, replaced on re-index)
Session 1 ──* Files touched   (snapshot, replaced on re-index)
Session 1 ──* Activity by day (snapshot, replaced on re-index)
Session 1 ──* Ordered event   (snapshot, replaced on re-index; ordered by seq)
Session 1 ──1 SessionContent  (FTS projection, replaced on re-index)
Session 1 ──* Turn            (snapshot, replaced on re-index; ordered by turn)
Session 1 ──* Footprint piece (snapshot, replaced on re-index; ordered by seq, each at one Turn)
Session 1 ──* Hook run        (snapshot, replaced on re-index; ordered by seq)
Session 1 ──* Guardrail hit   (snapshot, replaced on re-index; ordered by seq; *──0..1 Ordered event via event_seq)
Session 1 ──* Subagent        (snapshot, re-parsed with its session; Subagent *──0..1 Subagent via parent_agent_id)
Subagent 1 ──* Tool, Agent, Skill, Model usage, Files touched, Activity by day, Ordered event, Turn,
               Footprint piece, Hook run, Guardrail hit, SessionContent
                              (under its agent_key, the owner key; never counted as a session's)
Session 1 ··* Archived file   (via file_path = source_path, no FK; written by copying, outlives the source)
Session 1 ··* Format observation (as its sample_session_id, no FK; accumulating, outlives the session)
Format observation *··1 Format review (via kind, value, across every cc_version; no FK)
```

## Invariants worth naming explicitly

1. **`session_id` uniqueness is assumed, not enforced, across environments.** The
   schema has one `sessions` table keyed only by `session_id`; nothing scopes it by
   `source_env`. Safe today because Claude Code session IDs are UUIDs, but it means
   environment is metadata about a session, never part of what makes it the session
   it is. **Decision (F0):** warn, don't enforce. `_upsert_session` checks, before
   every write, whether the session_id already belongs to a *different* `source_env`
   than the one being written; if so it prints a warning to stderr and proceeds with
   the overwrite, which replaces the whole row, `file_path` and `project` included. A hard failure risked breaking routine re-indexing over a config
   change; this is cheap defense-in-depth against a collision that's expected to be
   astronomically rare given UUID session ids, not a real constraint.
2. **Re-parse is hash-, move- and version-triggered.** Every re-parse rewrites every
   `sessions` column, including `project`, `project_name`, `file_path` and
   `start_time`. A move (the recorded `file_path` is gone and the file was found at a
   new path) also triggers one, because a rename keeps the hash. `_file_hash` only looks at size+mtime,
   so a parser bug fix alone never changes it — `parser_version` (above) is what makes
   "unchanged file" and "already correctly parsed" two separate, separately-checked
   facts. A real consequence, confirmed during the Phase 1 live backfill: when a
   session's raw JSONL has since been deleted (Claude Code itself rotates/prunes old
   transcript files), there is nothing left to re-derive truth from, so its row can
   never be upgraded to a newer `parser_version` -- it stays frozen with whatever
   fields the schema had when it was last parsed (`parser_version IS NULL` for
   anything indexed before F0). This isn't a bug; it follows directly from "the raw
   file is the source of truth, the DB is a projection" -- a projection of a file that
   no longer exists can't be refreshed. **Archive exception (A1):** a row whose
   transcript is gone but has an archive copy (an **Archived file** row at its
   `file_path`) is re-parsed from that copy when a re-parse is due: after a pass's
   walk, `archive.rebuild_candidates` lists the rows due by `--force` or by
   `parser_version`, skipping session ids the walk visited, and the indexer parses the
   copy decompressed into a temp `<project-dir>/<session_id>.jsonl` (same stem,
   folder name, size and mtime), keeping the row's own `file_path` and `source_env`.
   `sessions index --session` falls back to the copy the same way. A row with
   neither a source nor a copy stays frozen, as above.
3. **Child-table lifecycle is not uniform.** Tool/Agent/Skill/Model usage/Files
   touched/Activity by day/Ordered event log/SessionContent are snapshots (delete+reinsert every index run). Topic is append-only for
   hook-sourced rows and add-only-if-absent for compaction-sourced rows. F5's
   `projects` table is a third kind, a shared *dimension*, not a per-session
   child: insert-or-update, pruned once no session points at it, and pointed at by many sessions rather
   than owned by one (see **Project** above). Any future table needs to pick
   one of these lifecycles deliberately, not inherit one by accident --
   `session_events` (N7) picked snapshot because every row is rederivable
   from the transcript. A1's `archive_files` is a fourth kind: one row per copied
   file, upserted by the copiers rather than by a parse, never touched by a
   re-index, and deleted only by opt-in pruning. A5's `format_observations` and
   `format_reviews` are a fifth kind, *accumulating*: a parse only widens a row (an
   earlier `first_seen`, a later `last_seen`, a later sample), and nothing deletes
   one, because what the format held can't be rebuilt for sessions whose files are
   gone.
   A2's `session_subagents` is a snapshot per row, like the per-session tables, but
   its rows are never deleted (as for `sessions`), and its children's facts share
   those tables under the child key (the owner key, **Subagent**): a child and its
   session are re-parsed and written together.
4. **Raw-JSONL parsing is (mostly) boundary-isolated.** Only `SessionIndexer._parse_session`
   and `topic_capture.py`'s own tail-reader touch transcript format assumptions
   directly. `_parse_session` hands its entries to pure modules: `parsing.py`
   (`scan_transcript`, the facts) and, since A5, `format_shape.py` (`observe`, which
   entry types, subtypes, block types and field names the entries hold, for the
   format-drift canary). `parsing.py` imports only `records`, `text.py`, `hook_shape.py` and the
   stdlib, and `format_shape.py` only `records` and the stdlib. A2's `subagent_shape.py`
   (the parent's `Agent`/`Skill` calls, a child's metadata fields, prompt and ending) is a
   third pure module, importing only `records`, `text.py` and the stdlib; `subagent_index`
   (A2 group 2) does its file reads. A3's `footprint_shape.py` (`measure`, the turns and the
   footprint pieces) is a fourth, importing only `records`, `text.py` and the stdlib. A4's `hook_shape.py` (hook runs,
   guardrail hits and the relabelled event log) is a fifth, with the same imports; `parsing.py` takes its rule for a
   failed result from it. `search.py`,
   `analyzer.py`, `resume.py` and `cli.py` only ever query SQLite — except two display readers, `analyzer.extract_exchanges` (through
   `get_context`) and `resume.last_messages` (the resume card), which re-read a JSONL
   file, but only for display of an already-identified session, never to establish
   identity or do indexing. A1 adds no reader: `archive.py` copies raw bytes and
   never parses them, and `transcripts.readable` hands these same readers (and
   `_parse_session`, for a rebuild) a plain file, the source or a temp decompression
   of its copy, so this invariant holds. Any new transcript-format assumption belongs in the indexer or the hook
   script, not spread into the query layer. F5's `resolve_project_identity` is a
   narrow, deliberate exception: it touches the filesystem (walking up from `cwd`
   looking for `.git`), not transcript format, and degrades to a pure-string
   fallback when the path isn't there to walk.

## What this baseline deliberately excludes

Skills/slash-commands used, per-model usage, and files touched are now modeled
(`session_skills`, F2; `session_models`, F6; `session_files`, N2), and full-text
search now covers Claude's own replies and compaction summaries, not just the
user's messages (`session_content`'s `role` column, N1). Dollar cost is
computed at query time from an optional config price table (N4), never
stored. Per-event ordering is now modeled too (`session_events`, N7).
Friction signals are modeled as four count columns on `sessions` (N8), not
a table of their own.
This document is the "what exists now" half of that pair; treat the roadmap as the
"what's proposed" half, and keep new entities' lifecycle choice (see invariant 3)
explicit when any of them land.
