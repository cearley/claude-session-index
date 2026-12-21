# Design

## Context

See proposal.md for the motivation. Current shapes:

- **Files** (read-only survey of all four environments, December 2026, saved in DOMAIN.md by task 1.1):
  - **Transcript:** `<projects>/<project-dir>/<session-id>/subagents/agent-<agent-id>.jsonl`, 972 in all.
  - **Orphans:** 362 of them (all 162 harness files among them) sit in 115 folders of `~/.claude` whose
    `<session-id>.jsonl` is gone, last written January–March 2026. Claude Code's cleanup removed the parent
    transcripts and left the folders. None of those sessions is in `sessions` or `archive_files`. That leaves about
    610 children with a session, all of them non-harness.
  - **Metadata:** `agent-<agent-id>.meta.json` beside 662 of them. Its keys:
    - `agentType`, `description`, `toolUseId`;
    - `finished`, which is `true` or absent;
    - `spawnDepth`;
    - optional `parentAgentId` (32 files) and `teamName` (35 files).
  - **No metadata:** the 311 files without one are all in `~/.claude` (Claude Code 2.1.25–2.1.39).
  - **Agent ids** are hex of 6, 7, 16 or 17 characters (235 of them are 6–7). Others have a name prefix: harness
    ones `aprompt_suggestion-` (136), `acompact-` (22) and `aside_question-` (4), and named agents
    `a<name>-<hex>`. Short ids mean an agent id alone isn't a safe global key.
  - **Entries:** entries carry `sessionId` (the parent's id) and `agentId` (the file's id); this holds for all
    311 files without metadata too. `fork-context-ref` entries carry `parentSessionId` instead. The task prompt is
    the first `user` entry, which is not always the first entry (93 files start with `attachment`, 9 with
    `fork-context-ref`). Entry types include
    `api-request`, `api-request-blob` and `api-request-shape`, which session transcripts may not have.
  - **Parent side:** the parent starts a child with an `Agent` call, or with a `Skill` call for a forked skill. The
    tool result carries `toolUseResult.agentId`: 520 results of `Agent` calls and 42 of `Skill` calls do.
    `meta.toolUseId` matches a parent call in 191 of 205 cases. Metadata may also have `stoppedByUser` and
    `isFork`.
  - **Teams:** teammates are subagents with `teamName`. No transcript anywhere else holds them.
  - **Other files:** `subagents/` also holds `model-calls/`, `*.forked-skill.json` and `*.marker.json`, which are
    not agents.
- **Index:**
  - The walk (`indexer._session_files`) reads only `<project-dir>/*.jsonl`, and
    `index_writers.write_snapshots(conn, ParsedSession)` writes the per-session tables, all keyed by `session_id`.
  - Foreign keys aren't enforced (no `PRAGMA foreign_keys`), although `schema.sql` declares them on the
    per-session tables. D1 relies on that.
  - A1 already archives the `<session-id>/` folder, `subagents/` included, with one `archive_files` row per file
    keyed by `source_path`.
- **Queries:**
  - 48 queries read `sessions`.
  - About 8 read a per-session table without joining `sessions`: `count_tools`, `count_agents` and the stats
    `top_tools` (`indexer.sql`), and `top_tools`, `top_skills`, `files_in_session` and `search_content`
    (`search.sql`). The event audits and model rollups already join or correlate on `s.session_id`.
- **Over the limits:** `indexer.py` (725 lines), `search.py` (734), `cli.py` (814), `analyzer.py` (616) and
  `parsing.py` (571) may not grow. `indexer.py::_parse_session` (24) and `cli.py::format_result` (16) are over the
  complexity limit and have to change, so they are refactored first. `scan_transcript` (78) is not touched.

## Goals / Non-Goals

**Goals:**
- A child gets every per-session fact a session gets, through the same parser and writers.
- Every existing command prints what it prints today, except search, which gains child hits (proposal item 4).
- A child can't leak into a session count, a time total or a session-id lookup.

**Non-Goals:**
- Telling what a subagent was for beyond its type, description and prompt.
- Splitting the parent's own time into "waiting on agents" and the rest.

## Decisions (for approval)

**D1. Children get their own table, and share the per-session tables under a child key.**
- **`session_subagents`**, one row per child, PK `agent_key`, where `agent_key = <session_id>/<agent_id>`.
  Neither id can hold a `/`, so the key is unique and its owner can be read from it.
- **Facts:** the per-session tables (`session_tools`, `session_agents`, `session_skills`, `session_models`,
  `session_files`, `session_activity`, `session_events`, `session_content`) hold a child's rows with
  `agent_key` in their `session_id` column. DOMAIN.md renames that column's meaning to "owner key": a session id
  or a child key. The `FOREIGN KEY … REFERENCES sessions` declarations on those tables are then violated by design,
  so DOMAIN.md says foreign keys stay off, and a test checks that `connect()` never turns them on.
- **Why:**
  - Every query that joins `sessions` drops children by itself, and that includes every time total (UC3).
  - The writers and the parser are reused unchanged.
  - About 8 queries need an explicit filter instead of 48 (D7).
- **Alternatives:**
  - **Children as `sessions` rows with a `parent_session_id` column.** All 48 `sessions` queries would need a
    "not a child" condition, and missing one leaks children into counts, `recent` and id lookups.
  - **Separate per-child tables** (`agent_tools`, …). That means eight more tables, eight more writers, and
    duplicates of every query that `--agents` touches.

**D2. Which files, and where the link facts come from.**
- **Discovery:** `subagent_index.child_files(transcript)` globs `<transcript-dir>/<stem>/subagents/agent-*.jsonl`
  without recursing. It skips the harness prefixes, a fixed tuple `HARNESS_PREFIXES` with a test. Ids such as `areview-…` or `aaudit-…` are named agents (`a<name>-<hex>`), not harness ones, and are indexed. A future harness
  prefix gets indexed and shows up in `sessions agents`, so it can be added.
- **Metadata** is read by `subagent_index` (I/O, outside the parsing boundary). A file that isn't a JSON object
  counts as absent. Only `agentType`, `description`, `toolUseId`, `finished`, `stoppedByUser`, `parentAgentId`
  and `teamName` are read, each kept only when it has the expected type.
- **Pure pass** `subagent_shape.py` (parsing boundary, imports only `records`, `text` and the stdlib):
  - `agent_calls(parent_entries) -> dict[agent_id, AgentCall]`: each `Agent` `tool_use` (id, `subagent_type`,
    `description`), and each `Skill` `tool_use` (type `skill:<skill>`, description its `args` if any), joined to
    the `tool_result` with the same `tool_use_id`. It takes the agent id from that
    entry's `toolUseResult.agentId` and `is_error` from the result block;
  - `child_prompt(entries) -> str | None`: the text of the first `user` entry (not the first entry) through `text.clean_user_text`, cut to
    300 characters.
- **Precedence:** metadata, then the parent call found through the agent id, then the parent call found through
  `meta.toolUseId`, then nothing.
- **How it ended:** `stopped` if `meta.stoppedByUser` is true, otherwise `failed` if the call's result is an
  error, otherwise `finished` if `meta.finished` or the result reports the work, otherwise `not observed`. A result whose `toolUseResult.status` is `async_launched` or `teammate_spawned`, or a fork with `background: true`, only says the agent started (363 of 522 `Agent` results are `async_launched`), so it doesn't count; those agents' metadata records `finished` (found in group 1). It is a `records.TextEnum` `AgentEnd`.
- **Orphans:** a `subagents/` folder whose session transcript is gone and that has no indexed session isn't
  indexed. There is no session to attach it to, and a stub session would put a fake row in every session count.
- **Alternative:** extending `scan_transcript` to collect the links. That's against §4.0 with a complexity of 78,
  and the links need both transcripts, not one.

**D3. Parsing a child reuses the session parse.**
- **Group 0** splits `indexer._parse_session` into three parts:
  - `_read_entries(path)`: the file I/O and JSON lines;
  - `_scan(entries)`: `scan_transcript`, the FTS text and `format_shape.observe`, giving a new
    `records.Snapshots`;
  - the session-only part: project, title, automation and the `sessions` row.
- **`ParsedSession`** then holds a `snapshots: Snapshots`, and `write_snapshots(conn, owner_key, snapshots)` no
  longer needs a `ParsedSession`.
- **`ParsedChild`** is a new record: the child's row fields plus its `Snapshots`.
- **Child time:** a child's active minutes come from the same `scan_transcript` facts, with the session's idle-gap
  setting. They are stored but never summed into time totals (D7).

**D4. A session and its children are one unit of re-parse and one transaction.**
- **When the unit is due:**
  - the session is due (today's rule);
  - or a child file has no row, or a different size or mtime from its row;
  - or a child row has an older `parser_version`.

  Children are compared by size and mtime, not by hash, so a pass over about 800 unchanged children reads no file
  contents. The child row stores `file_size`, `mtime_ns` and `file_hash`; the hash is for `sessions agents` and
  debugging, not the check.
- **Writing:**
  - Children are read and parsed **before** `_upsert_session`, outside its `try`, so a parsing bug in a child
    propagates, as one in a session does.
  - `_upsert_session` then writes the session and each parsed child's row and `write_snapshots` inside its
    existing `try`, before its one commit. A write failure rolls back the session and its children together.
  - A child that can't be read gets a stderr warning and is counted in the pass's `errors`. Its old row, if any,
    stays. With no old row, it gets a row with its link fields, size and mtime, no facts and a NULL `file_hash`,
    so it isn't due again until it changes. The tree prints it as `unreadable`.
  - `IndexOutcome` and `_reparse`'s result carry a child-error count, so a pass's `errors` includes them.
- **Every path:** `_index_file`, `index_session` and `_reparse` all call `subagent_index.index_children(conn,
  recorded_path, parent_entries, ...)`. It takes the session's **recorded** transcript path, never the temp copy
  `transcripts.readable` gives during a rebuild, which has no `subagents/` folder beside it. That covers the walk, `--session`, the SessionEnd hook (through
  `index_session`) and the archive rebuild.
- **Gone files:** a child file that's gone keeps its row and facts (as a session does). Nothing deletes child rows.
- **Alternative:** indexing children as separate units with their own hash check. A no-metadata child's type
  comes from the parent's entries, so the parent would be read anyway.

**D5. Archive rebuild of children.**
- **When:** `_reparse` of a session whose transcript is gone (A1 D6).
- **What it reads:** the session's archived files come from `ArchiveSQL.session_files`, filtered in Python to
  `<session-id>/subagents/agent-*.jsonl`. `transcripts.readable` returns only transcript rows today
  (`_transcript_row` drops `is_transcript = 0`), so it gains a keyword `child=True`. That accepts a sidecar row
  only when its path is a subagent transcript, and decompresses it to a temp `agent-<id>.jsonl`. Every other
  caller keeps today's behaviour.
- **A child whose source still exists** while its session is gone is read from the source.
- **Alternative:** rebuilding only sessions and keeping stale child rows. A `PARSER_VERSION` bump would then leave
  children of archive-only sessions on an old parser forever.

**D6. Schema step 17 and `PARSER_VERSION` 17.**
- **`session_subagents` columns:**
  - `agent_key` PK, `session_id`, `agent_id`, `parent_agent_id`;
  - `agent_type`, `team_name`, `description`, `prompt`;
  - `start_time`, `end_time`, `active_minutes`;
  - `interrupts`, `tool_errors`, `ask_user_questions`;
  - `ended` (`finished` | `failed` | `stopped` | `not observed` | `unreadable`), `model`, `cc_version`;
  - `file_path`, `file_size`, `mtime_ns`, `file_hash`, `parser_version`, `indexed_at`.

  It has an index on `session_id`.
- **Steps:** `sql/migrations/0017_session_subagents.sql` plus the same in `schema.sql`. Only writers migrate.
- **Re-parse:** `PARSER_VERSION` 17 makes the first pass re-parse every session that has a source or an archive
  copy, so existing children are indexed (session-indexing delta).
- **Lifecycle:** the table is a *snapshot* per row (DOMAIN.md invariant 3), and rows are never deleted, as for
  `sessions`.

**D7. Keeping children out by default, and `--agents`.**
- **Queries that join `sessions`** drop children by themselves: `recent`, `find`, `activity`, `analytics`,
  `cost`, `friction`, the event audits that join, and resume.
- **Queries that read a per-session table without joining `sessions`** get the condition
  `session_id IN (SELECT session_id FROM sessions)`:
  - the stats counts and top tools;
  - `tools`, `skills`, `files <path>`, `files --session`;

  Task 0.4 lists every such query from the `.sql` files. `search_content` gets the same session-only condition in
  group 2 (also under `--include-automated`, which today skips the `sessions` check), so search can't come back
  short before group 4 maps children to owners. A test indexes the fixture set with and without its child files
  and compares every `cli_compare` command except search, `doctor format` (child sightings move samples and add
  values), and `archive status`/`archive verify` (the child files are archived). That is the "Children are not sessions" scenario run
  over the whole command list, so a missed query fails it.
- **`--agents`** on `cost`, `friction`, `tools`, `skills`, `files` and `find --file` swaps whitelisted fragments
  in the `{owner}` slot. The default is the session-only form above. With the flag, each row is read through
  `LEFT JOIN session_subagents sub ON sub.agent_key = t.session_id`, with owner
  `COALESCE(sub.session_id, t.session_id)`, then joined or filtered against `sessions` on that owner. Filters,
  periods and buckets apply to the session, and session counts stay counts of sessions. Each query needs its own
  fill:

  | Query | Fill with `--agents` |
  |---|---|
  | `cost` and `cost_per_model` (tokens, and the per-model rows the prices come from) | the same owner join in both, so tokens and estimated cost always cover the same rows; tokens `SUM`, sessions `COUNT(DISTINCT owner)` |
  | `top_tools`, `top_skills` (`tools`, `skills`) | owner join; calls `SUM`, sessions `COUNT(DISTINCT owner)` |
  | `sessions_using_tool`, `sessions_using_skill` | owner join, `GROUP BY owner` with `SUM(use_count)`: one row per session |
  | `files <path>`, `files_in_session` | owner join, `GROUP BY owner, path, op`: counts summed, first and last times `MIN`/`MAX`, so a session's and its children's touches of one file merge into one row |
  | `find --file` (the `file` condition) | the condition's subquery reads owners |
  | `friction` | a session has a signal when its own count is above 0 or `EXISTS` a child in `session_subagents` with a count above 0; `--by skill` still buckets by the session's skills |

  Every fill is EXPLAINed by `tests/test_sql_slots.py`.
- **Time totals take no flag.**
- **Alternative:** `--agents` as a separate query per command. That doubles the template set for a one-fragment
  difference.

**D8. Search.**
- **`search_content`:** each match maps its `session_id` to an owner through `session_subagents`. The
  automated-session filter and the one-per-session dedupe use the owner. Today's filter, `session_id IN (SELECT
  session_id FROM sessions s WHERE …)`, would drop every child, so it changes to compare the owner.
- **`--mine`** adds `AND owner = session_id`, so children never match `--mine`.
- **One match per owner in SQL.** A session with 64 children can hold about 195 content rows, more than any fixed
  overfetch. `search_content` becomes a CTE that computes the owner and keeps
  `ROW_NUMBER() OVER (PARTITION BY owner ORDER BY rank) = 1`, then `LIMIT ?`, selecting only `rowid`, owner and
  role. A second query computes `snippet()` with `MATCH` restricted to those rowids, so snippets are built for at
  most `limit` rows, as today's overfetch bounds them. The Python dedupe and the `limit * 4` overfetch go away.
  Task 6.1 times a common term on the live copy against today's search.
- **Records:** `ContentMatch` gains `owner_id`. Group 2 keeps search output unchanged by filtering children out of
  `search_content` (D7). Group 4 replaces that with the owner mapping. `SearchHit` gains `agent: AgentRef | None` (type, agent id,
  description), set when the best match was a child's.
- **The card:** `cli.format_result` (16, split first in group 0) prints one more line for it:
  `  ↳ in subagent <type> <agent-id>: <description>`.
- **`--context`:** under such a hit it calls `analyzer.get_context(session_id, …, child=agent_ref)`. Only that
  keyword resolves a child, through `session_subagents.file_path`; `sessions context <id>` still resolves sessions
  only, inside `transcripts.readable` as today. `analyzer.py` doesn't grow
  (D11).

**D9. `sessions agents <session>`.**
- **Module:** `agents_cli.py` (new) holds the handler and the printer. `cli.py` only registers it.
- **Query:** `SubagentSQL.children_of` returns the children of the resolved session with their tool-call counts
  (`SUM(use_count)` over `session_tools`) and tokens (input, output, cache write and cache read over
  `session_models`).
- **Tree:** children are nested by `parent_agent_id`, and a parent agent that isn't indexed puts the child at the
  top level. Order is by `start_time`, then `agent_id`.
- **Line format:**

  ```
  <title> (<session-id>)
    Explore · Find the parser · 12 tools · 3m · 41.2k tokens · finished
      general-purpose [team ux] · Draft the copy · 4 tools · 1m · 9.8k tokens · completion not observed
  ```
- **Id resolution:** `search.resolve_session_id`. It returns an id of 36 characters or more unchanged without
  looking it up, and a child key is longer than 36. So `agents_cli` also checks that the resolved id is a row in
  `sessions`, and errors otherwise. That covers a child key and an unknown full id.

**D10. The format canary's sample for a child.**
- `sessions doctor format` prints a sample as `sample_session_id[:8]`, which for a child key is its parent's
  prefix, so the hint would open the parent. For a child key it prints `<parent[:8]>/<agent-id>` instead, and the
  hint says `sessions agents <parent[:8]>`.

**D11. Refactors first (group 0), and the line ledger.**
- **The refactors:**
  - `_parse_session` is split (D3).
  - `ParsedSession`'s per-session-table fields move to `records.Snapshots`, and `write_snapshots` takes an owner
    key.
  - `format_result` is split under 15.
  - `Filters` and its helpers move from `search.py` to `search_filters.py`, re-exported by name, so no import
    changes.
  - `get_context`'s session lookup moves to `transcripts.py`, beside `readable`, which leaves room for the
    child-key branch.
  - **`cli.py`:** the `_cmd_tools`, `_cmd_skills`, `_cmd_files`, `_cmd_cost` and `_cmd_friction` handlers move to
    `cli_usage.py`, as the table printers moved to `cli_tables.py` in A5. Those are the handlers that take
    `--agents`, and `HANDLERS` imports them.
  - **`indexer.py`:** the project-identity helpers (`resolve_project_identity`, `_display_name`, `_git_root`,
    `_hinted_root`, `_is_under_scratch_dir`, about 60 lines) move to `project_identity.py`, re-exported by name.
    `get_stats` moves to `index_stats.py`.
- **Ledger (lines, measured at the end of each group):**

  | Module | Now | Limit rule | Target |
  |---|---|---|---|
  | `indexer.py` | 725 | over 500, may not grow | ≤ 725 |
  | `search.py` | 734 | may not grow | ≤ 734 after `Filters` (≈ 95) leaves |
  | `cli.py` | 814 | may not grow | ≤ 814 |
  | `analyzer.py` | 616 | may not grow | ≤ 616 |
  | `parsing.py` | 571 | may not grow | 571 (version bump only) |
  | `subagent_shape.py`, `subagent_index.py`, `agents_cli.py`, `search_filters.py`, `cli_usage.py`, `project_identity.py`, `index_stats.py` | new | ≤ 500 | each ≤ 300 |

## Risks / Trade-offs

- **The owner key is overloaded.** A per-session table's `session_id` column now holds a child key too. A future
  query that reads one of those tables without joining `sessions` would count children. → The with-and-without
  comparison test (D7) covers every `cli_compare` command, and DOMAIN.md states the rule.
- **Downgrading.** An older release would count child rows in its direct-read queries (`tools`, stats). →
  `docs/DOMAIN.md` documents the one-statement cleanup (`DELETE … WHERE session_id LIKE '%/%'` on each
  per-session table), and the release notes mention it.
- **Harness agents are matched by name.** A new harness agent would get indexed until its prefix is added. → It
  shows in `sessions agents`, which is visible, and the canary flags new entry types.
- **The first pass is larger.** The first pass after upgrading also parses about 610 children. → Task 2.6 measures
  it on a tmp copy. A5's pass over 537 sessions took 34.6 s.
- **Orphan folders stay unindexed.** 200 non-harness children in 115 folders have no session (Context). → Not in
  scope, and DOMAIN.md records them. If their sessions are ever recovered, the normal walk picks them up.
- **The bare word `agents`** becomes a subcommand, so `sessions agents` no longer searches for "agents". → The
  README notes it: `sessions search agents` still searches.
- **"How it ended" can be wrong for background agents.** A background agent still running when the session ended
  reads as `not observed`. That is the honest answer, and the tree says "completion not observed".

## Migration Plan

- **Schema:** step 17 runs on the first write (an index pass or a hook re-index). Read paths don't migrate, and a
  DB without `session_subagents` reads as having no children. `sessions agents` prints the no-children line and
  search finds only sessions.
- **Re-parse:** `PARSER_VERSION` 17 re-parses everything with a source or an archive copy once.
- **Rollback:** the table can be dropped and the child rows deleted (Risks, Downgrading). The sessions' own rows
  are untouched.

## Open Questions

- None that change the specs or tasks. The known-list additions (task 2.5) are whatever today's subagent
  transcripts hold.
