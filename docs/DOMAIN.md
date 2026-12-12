# Domain baseline: objects and ontology

Status: **in progress — updated through roadmap F4** (parser versioning, the
session_id collision warning, the shared `text.py` noise-classification module,
Agent/Skill/slash-command tracking via the new `session_skills` table, real
compaction detection, and active-time tracking), on top of the v0.5.0 baseline
(commit `318425c`). Will be updated again as each further Phase 1 item (F5-F8) lands.
Scope: what the code actually models today. For planned additions (skills, files,
events, cost, etc.) see [`2026-12-usage-review-and-roadmap.md`](./2026-12-usage-review-and-roadmap.md).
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

## Core entities (persisted, each with a table)

### Session — `sessions`, PK `session_id`

The aggregate root. One row per JSONL file.

| Field | What it is |
|---|---|
| `session_id` | Natural key = the JSONL filename stem. **Assumed globally unique across every configured `projects_dir`.** Nothing qualifies it by environment — a same-named file in two environments would collide and overwrite. Not currently a known problem, but it's a load-bearing, unenforced assumption. |
| `project` / `project_name` | Two names for the same project concept — see **Project** below; not a separate table. |
| `title` / `title_display` | Auto- or user-derived label. `title_display` is latest-custom-title-wins; falls back to a compaction summary, then a heuristically-picked first user prompt. |
| `file_path`, `file_size`, `file_hash` | Identity/change-detection for the source file. `file_hash` = `md5(size:mtime)` — shallow by design (fast backfill). |
| `parser_version` | Stamped with the indexer's `PARSER_VERSION` constant on every (re)parse. `backfill_all`/`index_incremental` re-parse a row when its hash changed **or** `parser_version < PARSER_VERSION` (NULL counts as stale) — this is what lets a parser-logic fix reach existing rows without requiring `file_hash` to change (closes the gap in old roadmap item B9; carries out invariant 2 below). `sessions index --force` bypasses both checks and re-parses everything. |
| `source_env` | Which configured `projects_dir` this file was found under — see **Environment**. |
| `start_time`, `end_time`, `duration_minutes` | Wall-clock span of the transcript. |
| `active_minutes`, `active_days` | F4, fixes B5: `active_minutes` sums gaps between consecutive timestamped entries, excluding any gap over `idle_gap_minutes` (config, default 15) entirely -- not capping it, dropping it. `active_days` counts distinct **local** calendar dates with activity (timestamps are UTC in the JSONL; converted via `datetime.astimezone()`, which uses the indexing machine's local timezone). `duration_minutes` is kept as the wall-clock span but is no longer the "time spent" figure.|
| `exchange_count` | Count of raw `user`+`assistant` JSONL entries, not real conversational turns (roadmap B10). |
| `model`, `has_compaction`, `compaction_count` | First assistant model seen; whether compaction was ever detected (F3: either a legacy `type:"summary"` entry, or the current `type:"system", subtype:"compact_boundary"` marker); how many times. |
| `client`, `tags` | Optional labels — see **Client** and **Tag** below. Currently always NULL on live data. |
| `indexed_at`, `last_modified` | Bookkeeping, not domain facts. |

A Session has four derived relationships, all keyed by `session_id` with no enforced
FK beyond `ON DELETE CASCADE`:

- **1 → many Topic**
- **1 → many Tool**
- **1 → many Agent**
- **1 → 1 SessionContent** (its FTS projection)

### Topic — `session_topics`, PK `id` (autoincrement), FK `session_id`

An append-only timeline entry: something worth remembering happened at a point in the
session. Not a summary of the whole session — a point-in-time marker.

- `topic` (≤120 chars), `captured_at`, `exchange_number` (nullable), `source`
- `source` is the real type discriminator, an open string enum with four known values:
  `hook_periodic` (every 10 exchanges, live), `hook_precompact` (just before context is
  cut), `hook_session_end` (final capture), `compaction_summary` (pulled from the
  transcript's own `type: summary` entries during indexing).
- **Lifecycle differs from every other child table.** Tool and Agent rows are fully
  replaced on each re-index. Topic rows from the three `hook_*` sources are *never*
  deleted or regenerated by the indexer — they're the one thing a re-index cannot
  reconstruct, because they were derived live, from context the hook had and a later
  re-parse doesn't. The indexer only ever *adds* `compaction_summary` topics, and only
  after checking the exact `(session_id, topic, source)` triple doesn't already exist.
- Two independent writers: `SessionIndexer._upsert_session` (compaction_summary only)
  and `topic_capture.py`'s three `handle_*` functions (the hook_* sources). They don't
  coordinate beyond both appending to the same table.

### Tool — `session_tools`, composite PK `(session_id, tool_name)`

A per-session usage count for one tool name (`Read`, `Bash`, `mcp__basic-memory__bm_search`, …).
Fully replaced (delete-then-reinsert) on every re-index — a **snapshot of final totals**,
not an append log. Derived from `assistant` entries' `tool_use` content blocks.
`tool_name` strings for MCP tools follow `mcp__<server>__<tool>` (or
`mcp__plugin_<plugin>_<server>__<tool>`); there's no separate "MCP server" entity — that
grouping is done at query time by string-splitting `tool_name` (see the Appendix A query
in the roadmap).

### Agent — `session_agents`, composite PK `(session_id, agent_name)`

Same snapshot-replace semantics as Tool. Records subagent invocations: `agent_name` =
`input.subagent_type` on a dispatching `Agent` or `Task` tool_use block (F3 fixes B3 --
the parser now recognizes both tool names, since Claude Code renamed `Task` to `Agent`
sometime in 2026; `Task` is kept for old session files that still use it). A tool_use
with no `subagent_type` in its input defaults to `general-purpose`.

### Skill — `session_skills`, composite PK `(session_id, skill_name, source)`

New in F2. Same snapshot-replace semantics as Tool/Agent -- fully derivable from the
JSONL on every re-parse, no live-only component, so it follows DOMAIN.md invariant 3's
"snapshot" lifecycle rather than Topic's append-only one. `source` is `tool` (from a
`Skill` tool_use block's `input.skill`) or `slash` (from a user entry's `<command-name>`
wrapper, as classified by `session_index/text.py`). `skill_name` for a slash command
includes the leading `/` (e.g. `/ralph-tui-prd`) to keep the two sources visually
distinct even though they overlap conceptually (a skill invoked by name vs. invoked as
a slash command). There is no separate "MCP server" entity for tools, same as before --
that grouping is still done at query time by string-splitting `tool_name`.

### SessionContent — FTS5 virtual table `session_content`

Not modeled as a domain entity with its own identity — it's a search-optimized
projection, one row per `session_id`, of that session's first 50 user-message text
blocks (capped at 100K chars), rebuilt on every re-index. Queried only through FTS5
`MATCH`, never read as a record.

## Derived concepts (no table — string fields and config, not entities)

These four are *talked about* as if they were first-class domain objects (by the CLI's
`--client`, `--tag`, by "environment" in conversation), but none has independent
identity, a table, or a lifecycle. Knowing this matters before adding features that
assume otherwise (e.g. "list all clients" has nothing to enumerate beyond grouping
existing `client` strings).

- **Environment.** Not a row — a label derived from `source_env`, which is the absolute
  path to one of the `projects_dirs` configured in `config.py` (explicit config, or
  `~/.claude/projects` plus auto-discovered sibling `~/.claude-*/projects`). Display
  label (`env:personal`, `env:work`, `env:claude`) is computed on the fly by
  `search.py:_env_label()` from that path, every time — never stored.
- **Project.** Two representations of one concept, both columns on Session: `project`
  (the raw, often path-mangled directory name under a `projects_dir`) and
  `project_name` (a friendly label — either an explicit `config.project_names` entry or
  auto-generated by joining the last 1–2 hyphen-separated segments of the raw name). A
  "project" exists only as a grouping value shared by Session rows; there's no table a
  project could have its own attributes on, which is why a renamed or moved folder
  produces an orphaned raw name (roadmap B6) rather than updating one record.
- **Client.** An optional label matched by substring from `config.get_clients()` (a
  flat name list) against a session's early user text or its project name. No
  client table; `clients` isn't configured today, so this is structurally present but
  semantically empty on all current data.
- **Tag.** A string parsed out of the legacy `>>> NAME ...... [tags]` custom-title
  convention. Same situation as Client: a real parsing path exists, but nothing in
  current usage populates it.

## Relationships at a glance

```
Environment (config path) ──labels──> Session.source_env
Project (raw name + friendly name) ──groups──> Session.project / .project_name
Client (config name list) ──labels, 0..1──> Session.client

Session 1 ──* Topic           (append-only timeline; hook_* rows survive re-index)
Session 1 ──* Tool            (snapshot, replaced on re-index)
Session 1 ──* Agent           (snapshot, replaced on re-index)
Session 1 ──* Skill           (snapshot, replaced on re-index)
Session 1 ──1 SessionContent  (FTS projection, replaced on re-index)
```

## Invariants worth naming explicitly

1. **`session_id` uniqueness is assumed, not enforced, across environments.** The
   schema has one `sessions` table keyed only by `session_id`; nothing scopes it by
   `source_env`. Safe today because Claude Code session IDs are UUIDs, but it means
   environment is metadata about a session, never part of what makes it the session
   it is. **Decision (F0):** warn, don't enforce. `_upsert_session` checks, before
   every write, whether the session_id already belongs to a *different* `source_env`
   than the one being written; if so it prints a warning to stderr and proceeds with
   the overwrite. A hard failure risked breaking routine re-indexing over a config
   change; this is cheap defense-in-depth against a collision that's expected to be
   astronomically rare given UUID session ids, not a real constraint.
2. **Re-parse is hash- and version-triggered.** `_file_hash` only looks at size+mtime,
   so a parser bug fix alone never changes it — `parser_version` (above) is what makes
   "unchanged file" and "already correctly parsed" two separate, separately-checked
   facts.
3. **Child-table lifecycle is not uniform.** Tool/Agent/SessionContent are snapshots
   (delete+reinsert every index run). Topic is append-only for hook-sourced rows and
   add-only-if-absent for compaction-sourced rows. A future child table (per the
   roadmap's planned `session_skills`, `session_files`, `session_events`) needs to pick
   one of these two lifecycles deliberately, not inherit one by accident.
4. **Raw-JSONL parsing is (mostly) boundary-isolated.** Only `SessionIndexer._parse_session`
   and `topic_capture.py`'s own tail-reader touch transcript format assumptions
   directly. `search.py`, `analyzer.py`, and `cli.py` only ever query SQLite — except
   `analyzer.extract_exchanges`/`get_context`, which re-reads a JSONL file, but only for
   display of an already-identified session, never to establish identity or do
   indexing. Any new transcript-format assumption belongs in the indexer or the hook
   script, not spread into the query layer.

## What this baseline deliberately excludes

Per-event ordering, files touched, skills/slash-commands used, tokens/cost, and
friction signals are not modeled anywhere in the current schema — they're real gaps,
already cataloged with proposed new entities (`session_skills`, `session_files`,
`session_events`, `session_activity`, `session_models`) in the roadmap's Phase 2. This
document is the "what exists now" half of that pair; treat the roadmap as the "what's
proposed" half, and keep new entities' lifecycle choice (see invariant 3) explicit when
any of them land.
