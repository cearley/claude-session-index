# Usage review and improvement roadmap (December 2026)

Status: **Phases 1–3 complete (F0–F8, N1–N9, S1–S4); N10 deferred to Phase 4 (A2)** — final check in [§5](#5-final-check-results-2026-12-18)
Follow-up: Phase 4 (A1–A7) is in [`2026-12-tool-comparison-and-phase-4-roadmap.md`](2026-12-tool-comparison-and-phase-4-roadmap.md).
Source: review of the code at v0.5.0 (commit `318425c`) and of the live database
`~/.session-index/sessions.db` as of 2026-12-12 (1,769 sessions, 2026-04-21 → 2026-12-11).

This document has five parts:

1. [How the tool is actually used](#1-how-the-tool-is-actually-used): the real use cases the work must serve
2. [What's broken in the data](#2-whats-broken-in-the-data): defects, with evidence
3. [What it can't see](#3-what-it-cant-see): limitations of the current model
4. [Roadmap](#4-roadmap): every fix, capability and skill update, with acceptance criteria
5. [Final check results](#5-final-check-results-2026-12-18): UC1–UC5 against the live DB, Appendix A re-run

All numbers below come from read-only SQL against the live DB. Queries you can rerun are
in [Appendix A](#appendix-a-evidence-queries).

---

## 1. How the tool is actually used

### Environments

| `source_env` | Sessions | Exchanges |
|---|---:|---:|
| `~/.claude-bedrock/projects` | 1,224 | 164,694 |
| `~/.claude-personal/projects` | 426 | 76,913 |
| `~/.claude-work/projects` | 79 | 5,196 |
| `~/.claude/projects` | 40 | 3,231 |

Top projects: CommonMicro API (407), share chezmoi (316), ExternalIntegration FulcrumAppAPI (180),
time tracking (87 + 34 + 9, split across three names, see §2), wes marketplace (86), viewpoint home (72).

### Explicit `/session-index` requests (about 26 sessions, plus about 200 automatic skill loads)

The requests fall into four use cases. **Each new capability should map to one of these.**

**UC1. Find something Claude said or decided.**
- "Find my session yesterday where you laid out Options A (code modification), B (payload change) and C (Fulcrum schema change)."
- "Search for what you found when I asked about the Fulcrum API concerning Fulcrum form Javascript."
- "Find the prompt or prompts that were used to successfully extract the contents of … to markdown."
- "Find discussion of yq or jq for yaml/yml."
- "In which project did we do work with FrontEgg?"

**UC2. Find where something lives, or when it was last touched.**
- "Where is my freshbooks plugin defined?"
- "Look for a time-worksheet or timeworksheet skill being built. I need to find the path to its local repo."
- "When did we last work on the home/dot_claude/skills/setup-memory-workflow skill and its related scripts?"
- "Look for the most recent skill update in this project." / "Look for when we added mandatory step checklist."

**UC3. Activity and time reporting (feeds FreshBooks billing).**
- "Look at my session data for the past week. What have I been working on?"
- "Look for sessions from 05-11-2026 through 05-17-2026. Is there any activity?"
- One time-tracking session had to work out by hand that a session file "spans 12/1 2:12pm EST → 12/3 6:02am EST, mostly idle: only ~22min of actual activity."
- The time-tracking project has made 271 `mcp__freshbooks__create_time_entry` calls.

**UC4. Audit how sessions behaved.**
- "Look for any sessions, in this project, during which basic-memory project … *was not consulted at the very beginning* for session notes."
- "Look for churn when I used the /doctor skill."
- "Find my most recent session … where I ran /doctor and evaluate how that session went."

### The most frequent recall question doesn't reach the tool

**UC5. "Where did we leave off [on X]?"** appears 60+ times (for example "Where did we leave off on
our work on User Story 46868?", "…on our skillify work?", "…last work week?", "What did we accomplish
yesterday?"). basic-memory answers these today. session-index has no command shaped for it.

### Commands that are rarely or never used

`analytics`, `tools`, `topics`, `find --client`, `find --tag` and `synthesize` show little or no use.
`client` and `tags` are empty on every row, so the commands built on them have nothing to return.

---

## 2. What's broken in the data

| # | Problem | Evidence | Cause (in code) |
|---|---|---|---|
| B1 | **Junk titles** | 463 titles start with `<local-command-caveat>Caveat: The messages be…`, 201 with `<local-command-caveat>The command below was r…`, about 200+ with `<command-message>…`, 9+ with `Base directory for this skill:`, and 64 are NULL. That's roughly half of all sessions. | `indexer._pick_title_from_prompts` skips the prefix `Caveat:` but not the XML wrappers Claude Code now adds. |
| B2 | **Noisy search index** | About 10.3% of indexed text (3.1M of 30.0M chars) is harness noise. The session-index skill body itself is indexed, so a search for `"session index"` matches 229 sessions. Example text from other skills is indexed too (`your human partner: "How did we handle authentication errors in React Router before?"`). | `_parse_session` indexes every `user` text block: injected skill bodies, `<system-reminder>`, `<command-*>`, `<local-command-stdout>`, caveats. |
| B3 | **Agents never recorded** | `session_agents` has 0 rows. The `Agent` tool has 936 calls in 275 sessions. | The code only checks `tool == 'Task'`, and Claude Code renamed `Task` to `Agent`. |
| B4 | **Compaction never detected** | `has_compaction = 0` for all 1,769 sessions. Yet the PreCompact hook wrote `hook_precompact` topics for 91 sessions. | The code looks for `type == 'summary'`. Current Claude Code marks compaction with a `system` entry (`subtype: "compact_boundary"`) and a `user` message flagged `isCompactSummary: true`. **Verify against real files** (see §4.0). |
| B5 | **Inflated durations** | `SUM(duration_minutes)` is 6,386 hours over about 8 months. The longest session is 16,689 min (11.6 days). 59 sessions are over 1 day and 115 are 8–24 h. | Duration is the last timestamp minus the first, so idle time and resumed sessions count in full. |
| B6 | **Projects split or named badly** | `-Users-craig-Business-time-tracking` (34) appears with its raw folder name; `time tracking` (87) and `Time Tracking` (9) are counted separately; `private tmp` (44); `Users craig` (7). | `config.get_project_names()` builds names from the folders that exist at index time, from the last two hyphen-separated parts. A folder that's gone falls back to the raw name. The session's own `cwd` is ignored. |
| B7 | **Unused or orphan fields** | `client` and `tags` are NULL on all rows. `machine` (267 rows, value `craigs`) isn't written by any current code. `model` is NULL on 248 rows and `<synthetic>` on 37. | Client detection needs `clients` in config (not set). Tags need the original author's `>>> NAME ...... [tags]` title convention. `model` records only the first assistant model, which may be a synthetic or error message. |
| B8 | **`synthesize` can't work** | It calls `claude-3-5-haiku-20241022` through `anthropic.Anthropic()`. | That model is retired. The user runs Claude through Bedrock and has no direct API key. The skill already uses an in-session subagent instead. |
| B9 | **Re-indexing won't apply parser fixes** | — | `_file_hash` uses only size and modified time. `backfill_all` *also* skips files whose hash hasn't changed, so a parser fix is never applied to existing rows. |
| B10 | **"Exchanges" overcounted** | Average of about 141 "exchanges" per session. | `exchange_count` counts every `user` and `assistant` entry, including tool-result entries and the split assistant blocks of a single turn. |
| B11 | **LaunchAgent probably broken** | — | The plist runs `/usr/bin/python3 -m session_index.indexer`, but the package is installed with `uv tool`, so system Python can't import it. Indexing currently happens only through the SessionEnd hook and on CLI use. **Verify before changing.** |

---

## 3. What it can't see

| # | Gap | Impact |
|---|---|---|
| G1 | **Claude's replies aren't indexed.** Only user prompts are, and only the first 50 per session, capped at 100K chars. | UC1 ("find where you laid out options A/B/C") only succeeds by luck. |
| G2 | **No record of files touched.** Read, Edit and Write paths and Bash working folders aren't stored. | UC2 needs full-text guessing. |
| G3 | **Which skill ran isn't recorded.** The `Skill` tool has 1,418 calls in 667 sessions, but its `input.skill` isn't stored. Slash commands (`<command-name>`) aren't stored as data either. | Can't tell which skills are used or effective. UC4 audits of a specific skill (such as /doctor) aren't possible. |
| G4 | **No tokens or cost.** Every assistant message carries token counts (`usage`: input, output, cache read, cache creation). | No view of spend by project or model, no cache hit rate, and nothing to measure what the memory workflow costs. 1,224 sessions are on Bedrock. |
| G5 | **Automated sessions look like real work.** There are 44 `/private/tmp` plugin test runs, 113 sessions with two or fewer exchanges, and SDK/`-p` sessions. | They distort analytics and UC3 time reports. |
| G6 | **No working directory, git branch or Claude Code version stored.** | Can't answer "last session on this branch". The resume command can't be correct across environments. |
| G7 | **Order of events is lost.** Tools are stored as per-session counts only. | Can't answer UC4 questions like "was basic-memory consulted *at the start*". |
| G8 | **Subagent transcripts are invisible.** Their files live under `<project>/<session-id>/subagents/` (verify), and the indexer only reads `*.jsonl` at the top level of each project folder. | Work done by subagents can't be searched. Low priority; decide whether to index it as child rows. |
| G9 | **No signals of friction.** | Can't see where Claude struggles: interruptions, corrections, tool errors, questions back to the user. |

Context for G4 and G7: basic-memory accounts for **8,049 tool calls in 931 sessions**, more than half
of all sessions and about 12% of all tool calls. The user is actively building a memory workflow
(`setup-memory-workflow`), so measuring its overhead and whether its rules are followed is valuable.

---

## 4. Roadmap

### 4.0 Ground rules for the implementer

- **Check the session-file format before writing parser code.** This review was done from the DB only;
  the session files weren't read. Before writing parser code, sample real files from each environment
  (`~/.claude-bedrock/projects`, `~/.claude-personal/projects`, `~/.claude-work/projects`) and confirm
  the exact shape of: compaction entries; the `Agent` and `Skill` tool inputs; `message.usage`; and the
  `cwd`, `gitBranch`, `version`, `entrypoint`/`userType` and `isSidechain` fields. Also confirm the
  `tool_result` `is_error` field, the `[Request interrupted by user` text, the `<command-name>` and
  `<command-args>` wrappers, injected skill bodies (`Base directory for this skill:`), and where subagent
  transcripts are stored. Build a small, **anonymized test-data set** from these samples under
  `tests/fixtures/`.
- **Add tests.** The repo has none. Use pytest with fixture JSONL files covering every rule below.
- **Config resolution.** Any change touching `config.py`'s projects-dir resolution must pass the
  project skill `verify-config-resolution`.
- **Commits** follow Conventional Commits (enforced by `.githooks/commit-msg`; release-please reads
  them). One logical change per commit. Use `feat!:` only if the CLI or schema breaks backward
  compatibility.
- **Keep the database migratable.** Existing DBs must upgrade in place with `ALTER TABLE` and new
  tables. Never require users to delete `sessions.db`. Preserve hook-captured `session_topics` rows
  (`hook_periodic`, `hook_precompact`, `hook_session_end`), which can't be rebuilt from the session files.
- **Back up the DB** (`cp ~/.session-index/sessions.db ~/.session-index/sessions.db.bak-<date>`) before
  the first forced re-index against the live DB.
- The repo has OpenSpec commands (`/opsx:*`) and an `openspec/` directory. Using them for phase
  tracking is optional; the user decides.

### Phase 1: Fixes (one migration, then one forced re-index)

**F0. Parser versioning (fixes B9).**
Add `parser_version INTEGER` to `sessions` and a `PARSER_VERSION` constant. Incremental and backfill
runs re-parse a session when its hash changed **or** `parser_version < PARSER_VERSION`. Add
`sessions index --force` to re-parse everything.
*Acceptance:* changing `PARSER_VERSION` and running `sessions index` re-parses all rows; a second run
re-parses none.

**F1. One shared text-cleaning function (fixes B1, B2; also used by topic capture).**
Create one module (for example `session_index/text.py`) with `clean_user_text()` and
`classify_user_entry()`. Use them in the indexer (titles, search index), `topic_capture.py` and `analyzer.py`.
- Strip `<system-reminder>…`, `<local-command-caveat>…`, `<local-command-stdout>…`/`stderr`,
  `<task-notification>…` and similar wrappers.
- Recognize slash commands: pull out `<command-name>` and `<command-args>`. A session that starts with
  a slash command gets the title `/<name> <args>` (truncated).
- Drop injected skill bodies (text starting `Base directory for this skill:`) and text that is a
  skill's SKILL.md content. Record the skill name instead (see F2).
- Drop compaction summaries, interruption markers and tool-result-only entries from "user text".

*Acceptance:* after re-index, fewer than 1% of titles start with `<`. A search for `"session index"`
returns only sessions where the user actually discussed it. Topic capture uses the same cleaning.

**F2. Agents, skills, slash commands and MCP servers (fixes B3, G3).**
- Count agent use for `tool in ('Agent', 'Task')` from `input.subagent_type` (or the current field
  name; verify). Record a missing type as `general-purpose`.
- New table `session_skills(session_id, skill_name, source, use_count)`, where `source` is `tool`
  (from the Skill tool's input) or `slash` (from `<command-name>`).
- Allow MCP tools to be grouped by server: either a derived `mcp_server` column on `session_tools` or
  a grouping done at query time. Names look like `mcp__<server>__<tool>`; plugin servers look like
  `mcp__plugin_<plugin>_<server>__<tool>`.
- CLI: `sessions skills [name]` and `sessions find --skill <name>`. `sessions tools --by-server`.

*Acceptance:* `session_agents` has about 275+ sessions. `sessions skills` lists counts. `find --skill doctor` works.

**F3. Compaction (fixes B4).**
Detect compaction with the current markers (verified in §4.0), and keep the old `type: summary`
handling for older files. Store each compaction summary (text, first about 2,000 chars) as a
`session_topics` row with `source='compaction_summary'`, and add the full text to the search index
(see N1). Store `compaction_count`.
*Acceptance:* `has_compaction=1` on at least the 91 sessions with `hook_precompact` topics.

**F4. Active time (fixes B5, serves UC3).**
Add `active_minutes`: the sum of gaps between consecutive timestamped entries, where any gap larger
than `idle_gap_minutes` (config, default 15) counts as 0 (or as a small fixed amount; pick one and
document it). Also store `active_days` (distinct local dates with activity), using the local time
zone, not UTC. Keep `duration_minutes` as the wall-clock span but stop using it for "time spent".
All analytics use `active_minutes`.
*Acceptance:* the total over all sessions is plausible (well under 8 h per active day on average).
Session `475970e6…` reports about 22 min.

**F5. Project identity, working directory and branch (fixes B6, G6).**
Store `cwd` (most common, or first), `git_branch` (last seen), `cc_version`, and `entrypoint` (or
the equivalent field). Name projects from `cwd`: use the git repository's root folder name when
available, otherwise the last path segment. Merge names case-insensitively. A `project_names` entry
in config still overrides. Keep the raw `project` folder name.
*Acceptance:* no `-Users-…` raw names in `stats`; `time tracking` appears once; the CLI accepts
`--project .` (resolved from the current folder).

**F6. Model and exchange accuracy (fixes B7, B10).**
Record `model` as the most-used non-synthetic model, and add a `session_models(session_id, model,
messages, …usage)` breakdown (shared with N4). Make `exchange_count` mean real user turns (user text
entries after F1 cleaning). Add `message_count` for the raw count if it's still useful.

**F7. Clean up `client`, `tags`, `machine` and `synthesize` (fixes B7, B8).**
- `machine`: find out where it comes from (maybe an older version or another tool). Then either write
  it properly (`socket.gethostname()`; useful if the DB syncs between machines) or document it as
  legacy. Don't drop it without the user's approval.
- `tags`: keep parsing the old title convention, but also derive tags automatically (slash commands
  and skills used, `automated` from N6). Or remove `--tag` from the skill text if it stays empty. Ask the user.
- `client`: keep it optional. Allow mapping project to client in config as well as keyword matching.
  The user's clients aren't configured today. Ask whether they want this (it relates to FreshBooks billing in UC3).
- `synthesize`: remove the direct-API path or make it optional, using Bedrock when
  `CLAUDE_CODE_USE_BEDROCK`/AWS settings are present. The skill should keep using the in-session
  subagent. Simplest acceptable fix: remove the command and the `[synthesis]` extra, and document the
  skill-based synthesis. Confirm with the user.

**F8. LaunchAgent (fixes B11).**
Verify the problem first. Then point the plist at the `uv tool` entry point (`sessions index`,
resolved through `which sessions` at install time) and document installing it. Or remove the
LaunchAgent if the SessionEnd hook plus indexing on CLI use is enough.

### Phase 2: New capabilities

**N1. Index Claude's replies (fixes G1, serves UC1).**
Change the search table to separate columns (`user`, `assistant`, `summary`) or store one row per
role. Index the cleaned assistant *text* blocks (not tool calls) with a size cap per session
(configurable; for example 200K chars, keeping the most recent text when truncating), plus compaction summaries.
CLI: `sessions "q"` searches all columns; `--mine` limits to user text and `--claude` to assistant
text. Snippets say where the match was.
*Acceptance:* the "Options A (code modification), B (payload change) and C (Fulcrum schema change)"
session can be found by searching `"payload change" "schema change"`.

**N2. Files touched (fixes G2, serves UC2).**
New table `session_files(session_id, path, op, count, first_ts, last_ts)`. Paths come from
Read/Edit/Write/MultiEdit/NotebookEdit inputs (and optionally Grep/Glob path arguments). Store both
absolute and project-relative paths. CLI:
- `sessions files <path-substring>`: sessions that touched it, newest first, with op counts
- `sessions find --file <substr>`
- `sessions files --session <id>`: files touched in one session

*Acceptance:* "when did we last work on setup-memory-workflow" is answered by
`sessions files setup-memory-workflow`.

**N3. `sessions resume` (serves UC5).**
`sessions resume [--project .|<name>] [--branch <b>] [-n 3]` prints, for the latest sessions in that
project (and branch):
- title, date, environment, active minutes
- the last 2–3 cleaned user prompts
- Claude's last substantial message (truncated)
- files edited (from N2) and the latest compaction summary, if any
- the exact command to resume: `cd <cwd> && CLAUDE_CONFIG_DIR=<env dir> claude --resume <id>`.
  Leave `CLAUDE_CONFIG_DIR` out for the default `~/.claude` environment.

`--project .` resolves the current folder (git root) against the stored `cwd`.
*Acceptance:* running it inside the FulcrumAppAPI checkout shows that project's last sessions with a
correct resume command.

**N4. Tokens and cost (fixes G4).**
Add up `message.usage` per session and model (input, output, cache read, cache creation). Remove
duplicate streamed assistant entries for the same message (verify: they may share `message.id` or
`requestId`). Optionally put a price table in config (per model; Bedrock and API prices differ) and
compute an estimated cost. CLI: `sessions cost [--week|--month|--days N] [--by project|model|env|day]`.
Show cache hit rate (`cache_read / (cache_read + input)`).

**N5. `sessions timesheet` (serves UC3).**
`sessions timesheet [--week|--last-week|--from D --to D] [--by day|project|day,project] [--format table|csv|json|md]`.
Uses `active_minutes` split across local days (a session spanning midnight or several days is split
by the activity in each day, so active time per day needs per-day buckets stored or computed from
timestamps: store `session_activity(session_id, local_date, active_minutes)`). Excludes automated
sessions by default. Each row lists the session titles and IDs as evidence. The output should go
straight into the FreshBooks workflow in the time-tracking project. **Ask the user which columns
their FreshBooks time-entry step expects.**

**N6. Flag automated sessions (fixes G5).**
`is_automated` is true for: `cwd` under `/private/tmp` or `/tmp`; `entrypoint` showing SDK or `-p`
(verify the field); cleaned user turns ≤ 1 with no edits; or any project listed in
`exclude_projects` in config. Analytics, timesheet, cost and recent exclude them by default;
`--include-automated` shows them.

**N7. Ordered event log (fixes G7, serves UC4).**
New table `session_events(session_id, seq, ts, kind, name, detail)`. `kind` is one of
`user`/`tool`/`skill`/`slash`/`agent`/`compact`/`interrupt`/`error`; `name` is the tool or skill
name; `detail` holds short info such as a file path. Keep it compact (no message text). This enables
queries like "was a `mcp__basic-memory__*` call among the first N events". CLI:
`sessions audit first-tool --match 'basic-memory' [--project ...]`: sessions where no matching tool
appeared within the first K tool calls (or before the first edit). Keep it generic: one or two audit
commands plus documented SQL recipes, not a framework.

**N8. Friction signals (fixes G9).**
Count per session: `interrupts` (`[Request interrupted by user`), `tool_errors` (tool results with
`is_error`), `ask_user_questions` (AskUserQuestion calls), and `corrections` (user turns starting
with a short list of patterns such as "no,", "that's wrong", "not what I", "you didn't", "why did
you"; keep the list in config). CLI: `sessions friction [--by project|skill] [--days N]`.

**N9. Memory-workflow overhead report.**
Combine N4 and N7: basic-memory calls per session, the share of tool calls, their position (the
first K calls versus later), and an estimate of the tokens they used where they can be attributed
(the size of their tool results, if available). CLI: `sessions report memory [--days N]`. This one
is specific to the user and is the last priority.

**N10 (optional, ask first). Index subagent transcripts (G8).**
If subagent transcripts are found, either index them as child rows (`parent_session_id`) or add
their tool, file and usage counts to the parent session. Default: add them to the parent.

### Phase 3: Skill, docs and analytics updates

**S1. `skills/session-index/SKILL.md`:**
- Route the five use cases. UC5 ("where did we leave off / what did we do yesterday / last week")
  goes to `sessions resume --project .` (with basic-memory still checked first if the user's memory
  workflow says so). UC2 goes to `sessions files`. UC1 goes to search (both columns), then
  `sessions context`. UC3 goes to `sessions timesheet`. UC4 goes to `sessions audit` and `friction`
  (or SQL recipes).
- Name the real environments: `bedrock`, `personal`, `work`, and default `claude`.
- Resume links must include the folder and environment:
  `cd <cwd> && CLAUDE_CONFIG_DIR=~/.claude-<env> claude --resume <id>`.
- The synthesis step uses the `Agent` tool (not `Task`) with a small, fast model.
- Add a short "raw SQL" section (DB path and schema summary) for questions the CLI doesn't cover.
- Update `version:` and remove any mention of removed commands.

**S2. `analytics` output:** use active time; break down by environment, model, skill and MCP server;
exclude automated sessions; include cost when N4 is present.

**S3. Docs:** update `README.md`, `CLAUDE.md` (architecture, schema, the "no tests" line, commands)
and `hooks/settings-snippet.json` if hook behavior changes. CHANGELOG entries come from release-please; don't edit by hand.

**S4. Topic capture:** use the F1 cleaning. When a compaction summary is available, the PreCompact
hook should store something more useful than the last prompt. Remove topic-capture state for
sessions that ended (the state file grows with no limit).

### Suggested order

1. §4.0 (check the format, create test data, set up pytest)
2. F0 → F1 → F2 → F3 → F4 → F5 → F6, as one schema migration, then a forced re-index **after backing up the live DB**
3. F7, F8 (needs answers from the user)
4. N1 → N2 → N3 (the highest-value capabilities), then N6 → N5 → N4 → N7 → N8 → N9 → N10
5. S1–S4, then check every use case in §1 against the live DB and report the results

### Final check (definition of done)

Run each example question from §1 (UC1–UC5) through the updated skill and CLI against the live DB,
and record the command used and whether it found the right session(s). Re-run the Appendix A queries
and compare with the numbers in §2.

---

## 5. Final check results (2026-12-18)

Run against the live `~/.session-index/sessions.db` with the branch CLI (`uv run sessions …`),
code at `335643a` plus this commit, `PARSER_VERSION` 14, 273 tests passing.

### Live DB migration (prerequisite)

Before the check, the live DB was still at the F8 state: the newest rows were at `parser_version`
7, 1,348 rows had none, and `session_files`, `session_activity` and `session_events` didn't exist.
The `uv tool` install that the hooks and LaunchAgent run is still **v0.5.0**, so since Dec 12 it
had been adding rows with the old parser (43 of them). With the user's approval:

1. Backed up the DB with `sqlite3 .backup` to `sessions.db.bak-20261218112317` (integrity ok, 1,815 sessions, 4,283 `hook_*` topics).
2. Ran `uv run sessions index --backfill --force`: 486 files indexed, 0 errors, 12 s.
3. After: 1,827 sessions (12 new files picked up), 486 rows at v14. 1,305 rows (NULL) and 36 rows (v7) have no source file left, so they're frozen per invariant 2 (all 36 checked: none has a file). There are still **4,283 `hook_*` topics**, so the "re-index never deletes hook topics" invariant held.

New tables after the migration: `projects` 148, `session_skills` 757, `session_models` 475,
`session_files` 2,761, `session_activity` 550, `session_events` 27,907, `session_agents` 184
(116 sessions).

**Still open:** the `uv tool` install is v0.5.0. Until it's reinstalled from this branch (after the
merge to `main`), each SessionEnd hook re-writes that session's row with the old parser. The next
branch-code index pass re-parses it, because a NULL `parser_version` counts as stale, so the damage
is temporary, but it's still churn.

### UC1–UC5 walkthrough

The transcripts behind the original §1 requests (Apr–Oct 2026) have since been rotated off disk.
Their rows are frozen with v0.5.0-era content, so "right session" means "the result is the
relevant kind of session and is reachable." Source files reach back only to 2026-11-12.

| UC | Command | Result |
|---|---|---|
| UC1 | `sessions search "Option C" --claude` | ✅ Matches now come from Claude's replies (marked `(assistant)`), which was impossible before N1 (G1). Top hit 93bcb2b9 is a FulcrumAppAPI options discussion. |
| UC1 | `sessions search "Fulcrum form javascript"` / `"yq jq"` / `"extract markdown prompt"` | ✅ Returns relevant sessions (FulcrumAppAPI, chezmoi). |
| UC1 | `sessions search "FrontEgg"` | ⚠️ Only hit is this roadmap's own session. The original FrontEgg session's file is gone, and its frozen v0.5.0 content doesn't contain the word. |
| UC2 | `sessions files time-worksheet` / `files setup-memory-workflow` | ✅ Exact paths, op and date (e.g. `.../skills/setup-memory-workflow/scripts/lib-pieces.sh`, Edit, 2026-12-17). This was full-text guessing before N2. |
| UC2 | `sessions files freshbooks` | ⚠️ No matches: no session since 2026-11-12 touched a freshbooks plugin file. `search "freshbooks plugin"` finds the time-tracking session (e31a3fcd). |
| UC3 | `sessions activity --week` and `--week --by project` | ✅ Active hours per local day/project, e.g. 12-17 08:34 over 11 sessions; e31a3fcd counts 40 active min against an 8,092 min wall span (B5). |
| UC3 | `sessions activity --from 2026-05-11 --to 2026-05-17` | ✅ "No activity in range" is correct: the DB holds no sessions that week at all. |
| UC4 | `sessions audit first-tool --match basic-memory --project .` | ✅ Lists the 4 session-index sessions whose first 10 tool calls skipped basic-memory, this one included. |
| UC4 | `sessions skills doctor`, `find --skill doctor`, `friction --by skill --days 30` | ✅ Finds `/doctor`, `/memory-doctor` and `omc-doctor` runs, slash and tool forms separately. Friction counts per skill work. |
| UC5 | `sessions resume --project .` / `--project chezmoi` | ✅ Latest session per project with its last prompts, Claude's last reply, files touched, and a working `cd … && CLAUDE_CONFIG_DIR=… claude --resume …` line. |
| — | `sessions report memory --days 7`, `cost --week --by env` | ✅ 16 of 49 sessions used basic-memory (177 of 5,373 tool calls, 3.3%). Per-env tokens and cache-hit rate. |

### Appendix A re-run vs §2

Rows at v14 (486) are what the fixes can reach. Frozen rows keep their old values.

| §2 item | Then (2026-12-12, 1,769 sessions) | Now (1,827 sessions) |
|---|---|---|
| B1 junk titles | 463 + 201 caveat, 200+ `<command-message>`, 9+ skill body, 64 NULL | v14 rows: **0** caveat / `<command-message>` / skill-body titles, 51 NULL. Frozen rows still have 590 + 170 + 6. **New noise:** titles starting `This session is being continued…` (32), `<hc from=…>` and `<pasted_content …>`. Candidates for a follow-up text.py rule. |
| B2 search noise | `"session index"` matched 229 sessions | **20** sessions (28 FTS rows) |
| B3 agents | `session_agents` 0 rows; `Agent` 936 calls / 275 sessions | **184 rows / 116 sessions**; `Agent` 988 calls / 283 sessions (the rest are frozen rows) |
| B4 compaction | `has_compaction` 0 for all | **33** sessions (32 at v14), 50 compactions; 33 `compaction_summary` topics (S4/PostCompact) |
| B5 durations | 6,386 h wall-clock | Wall-clock unchanged (6,916 h); v14 rows: 2,747 h wall vs **208 h active** |
| B6 project names | `time tracking` 87 / `Time Tracking` 9 / raw `-Users-craig-Business-time-tracking` 34 | `project_name` kept for back-compat (time tracking 88); grouping now goes through `projects` (148 cwd-derived rows) |
| B7 fields | `client`/`tags` NULL everywhere; `model` NULL 248, `<synthetic>` 37 | v14: `client` set on all, `tags` on 318/486, `model` NULL 53 (all have no assistant usage at all), `<synthetic>` 3 |
| B10 exchanges | avg ~141 | v14: **6.4** real turns avg (`message_count` 149.8 keeps the raw figure) |
| G5 automated | not flagged | 251 of 486 v14 rows flagged `is_automated` (hidden by default) |
| MCP breakdown | basic-memory 8,049 calls / 931 sessions | basic-memory 8,167 / 945; then playwright plugin 1,148, freshbooks 321 |

### Schema drift check

Diffed the live schema (`PRAGMA table_info` for every table, plus indexes) against a fresh DB created
by the branch's `SessionIndexer.connect()`: **no drift**. Same 16 tables (10 domain tables, the FTS5
table and its shadow tables) and the same indexes. `docs/DOMAIN.md` documents all 10 tables. It
didn't name three count columns (`session_tools.use_count`, `session_agents.invocation_count`,
`session_skills.use_count`), and this commit adds them.

### Before/after summary

- **Phase 1 (F0–F8):** parser versioning, shared `text.py` cleaning, agent/skill/slash/MCP tracking, real compaction detection, active time, `projects` entity with cwd/branch/version, accurate model and exchange counts, `client`/`tags`/`machine` cleanup and `synthesize` removal, and a working LaunchAgent installer.
- **Phase 2 (N1–N9):** Claude's replies indexed (`--mine`/`--claude`), `session_files` + `sessions files`, `sessions resume`, tokens/cache/cost (`sessions cost`), active time by day (`sessions activity`, the generalized N5), automated-session flagging, the `session_events` log + `sessions audit first-tool`, friction signals + `sessions friction`, and `sessions report memory`.
- **Phase 3 (S1–S4):** SKILL.md routing to the final command set, `analytics` by env/model/skill/MCP with cost, README/CLAUDE.md brought current, and topic capture using F1 cleaning plus a PostCompact hook.
- **N10 (subagent transcripts, G8)** isn't abandoned. It's deferred to Phase 4 item A2 in [`2026-12-tool-comparison-and-phase-4-roadmap.md`](2026-12-tool-comparison-and-phase-4-roadmap.md).

---

## Appendix A: Evidence queries

```sql
-- junk titles
SELECT substr(title_display,1,45) t, COUNT(*) n FROM sessions GROUP BY t ORDER BY n DESC LIMIT 25;
-- agents and compaction
SELECT COUNT(*) FROM session_agents;
SELECT has_compaction, COUNT(*) FROM sessions GROUP BY 1;
SELECT source, COUNT(*), COUNT(DISTINCT session_id) FROM session_topics GROUP BY 1;
SELECT tool_name, SUM(use_count), COUNT(*) FROM session_tools WHERE tool_name IN ('Agent','Task','Skill') GROUP BY 1;
-- durations
SELECT SUM(duration_minutes)/60.0 FROM sessions;
SELECT substr(session_id,1,8), duration_minutes, exchange_count FROM sessions ORDER BY duration_minutes DESC LIMIT 6;
-- project names
SELECT project_name, COUNT(*) FROM sessions GROUP BY 1 ORDER BY 2 DESC;
-- search-index noise
SELECT COUNT(*) FROM session_content WHERE session_content MATCH '"session index"';
-- MCP servers
SELECT CASE WHEN tool_name LIKE 'mcp__%' THEN substr(tool_name,6,instr(substr(tool_name,6),'__')-1) ELSE 'builtin' END s,
       SUM(use_count), COUNT(DISTINCT session_id) FROM session_tools GROUP BY s ORDER BY 2 DESC;
```
