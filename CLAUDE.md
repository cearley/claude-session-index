# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

> Forked from [lee-fuhr/claude-session-index](https://github.com/lee-fuhr/claude-session-index). This fork is maintained at [cearley/claude-session-index](https://github.com/cearley/claude-session-index).

## Setup & Commands

```bash
# Install for local development (editable)
pip install -e .        # or: uv sync

# Tests (pytest; JSONL fixtures under tests/fixtures/)
uv run pytest

# Code-quality checks: ruff, ruff format, pyright, pylint, complexipy (versions pinned in the justfile).
# Whole package by default. Fails only on findings lint-baseline.json doesn't record (keyed without line
# numbers; complexipy by score); ruff format stays strict. scripts/lint_ratchet.py does the comparison.
just lint [files...]
just lint --all                      # also print the recorded findings
just lint-baseline [--allow-growth]  # rewrite the baseline; refuses to grow it without the flag
just fix [files...]     # ruff's safe fixes + formatting

# Enable the Conventional Commits check (one-time, per clone)
git config core.hooksPath .githooks
```

The package installs five entry points: `sessions` (unified CLI), `session-index`, `session-search`, `session-analyze`, `session-topic-capture`.

```bash
# Common CLI usage
sessions "webhook debugging"          # full-text search (default)
sessions index                        # index new/modified sessions
sessions index --backfill             # re-index everything
sessions stats                        # database overview
sessions recent 20                    # last N sessions
sessions analytics --week             # this week's stats

# Re-index a single session by ID prefix
sessions index --session a5b111c6
```

Other subcommands: `context`, `find`, `agents`, `tools`, `skills`, `files`, `activity`, `cost`, `friction`, `resume`, `audit first-tool`, `report memory`, `topics`, `footprint <id>`, `footprint --by <group>`, `hooks [--name X]`, `postmortem <id>`, `skills --retired`, `archive status`, `archive verify [--recompress] [--repair]`, `doctor format [--all] [--ack [VALUE ...]]` — see `README.md` § The CLI.

The test suite lives in `tests/` (69 test modules, 1701 tests as of Dec 2026). Run `uv run pytest` before committing.

Refactors that must not change output are checked with `scripts/cli_compare.sh <old-ref> [db] [config]`: it runs
about 70 `sessions` commands from a worktree of `<old-ref>` and from the working tree on copies of one read-only DB
snapshot, and prints IDENTICAL or the diff (it uses `.venv`, so run `uv sync` first).

**Types:** new code must be fully typed (pyright strict, ruff `ANN`, both ratcheted by `just lint`). `docs/TYPES.md` has the conventions: stdlib only, frozen dataclasses for records, `records.TextEnum` (a `str, Enum`) for closed sets, `X | None` rather than sentinels, and no `Any`. These map one to one onto Rust structs, enums and `Option`. A function already over complexipy's threshold gets refactored before it's extended (roadmap §4.0; see `docs/TECH-DEBT.md` for who does which).

## Architecture

The package (`session_index/`) has thirty-six modules with clear separation of concerns, plus SQL files under `session_index/sql/` and typed records under `session_index/records/`:

**`indexer.py`** — `SessionIndexer` class. Walks `~/.claude/projects/**/*.jsonl` (Claude Code session files), hands each JSONL to `parsing.py`, and writes the result to SQLite. Schema has eighteen tables: `sessions`, `projects`, `session_topics`, `session_tools`, `session_agents`, `session_skills`, `session_models`, `session_files`, `session_activity`, `session_events`, `session_subagents`, `session_turns`, `session_footprint`, `session_hooks`, `session_guardrails`, `archive_files`, `format_observations`, `format_reviews` (see `docs/DOMAIN.md`). A session's subagent transcripts are indexed with it as one unit (`subagent_index`), their facts stored in the per-session tables under the child key `<session_id>/<agent_id>`. Each file of the walk goes through `_index_file`, which first calls `archive.sweep_session`; after the walk, `_rebuild_archived` re-parses due rows whose transcript is gone from their archive copies, and `archive_admin.prune` runs when `archive_keep_days` is set. `connect()` brings the schema up to date through `schema.migrate`. Uses file hashes plus a `PARSER_VERSION` stamp for incremental updates and FTS5 virtual table for full-text search over session content.

**`schema.py`**: schema creation and migrations. A new DB gets `sql/schema.sql`. Existing DBs run the ordered `STEPS` (`sql/migrations/NNNN_<name>.sql` files and Python functions), tracked by `PRAGMA user_version`. Pre-A0 DBs (version 0) are placed by `infer_version` from their tables and columns. A schema change means a new step plus an edit to `schema.sql`; never edit an existing step. Only writers migrate; read paths never change the schema.

**`sql/__init__.py`**: the SQL layer. `Queries` subclasses (`IndexerSQL`, `SearchSQL`, `AnalyzerSQL`, `ArchiveSQL`, `MigrationSQL`) load `sql/<module>.sql` files of `-- name: <query>` sections, one `str` attribute per query, and fail at import on a missing or extra name. Call sites read `conn.execute(IndexerSQL.insert_event, params)`. `connect()` is the one connection setup (Row rows, busy timeout, and WAL for writers). Dynamic queries carry `{slots}` filled only by a `Template` from whitelisted fragments (the `--by` maps and fixed fragments in `search.py`, `analyzer.py` and `footprint.py`), with `{where}` from `search_filters.Filters`, the shared WHERE builder whose conditions all come from `Filters.CONDITIONS`; values stay `?` parameters, and lists are one JSON param read with `json_each(?)`. New SQL goes in a `.sql` file, not a Python string; `tests/test_sql_loader.py` runs `EXPLAIN` on every fixed query, and `tests/test_sql_slots.py` on every template with each slot filled by each fragment and Filters condition, plus the no-SQL-literals scan.

**`records/`**: the typed records that every `search.py`/`analyzer.py` query and the parser return (stdlib only; `base.py`, `search.py`, `analyzer.py`, `transcript.py`, `subagent.py`, `archive.py`, `format.py`, `footprint.py`, `hooks.py`, `postmortem.py`, `skills.py`, plus `args.py` and `settings.py` for the CLI and config boundaries, all re-exported from `records/__init__.py`). Row records are frozen dataclasses holding exactly one query's columns, built by `rows_as`/`row_as`, which raise when the columns aren't exactly the fields; `tests/test_records.py` checks every query and template fill against its record, and a scan fails if a mapped record lacks that check. Values Python adds go on a wrapping result record (`SearchHit`, `CostLine`, `Priced`). The unions callers branch on across modules (`DbStats | StatsUnavailable`, `Context | ContextError`) are tagged by a `kind` field: compare the tag, not `isinstance`, because in script mode the classes can come from two copies of the package. Closed string sets (`--by`, `--format`, event kinds) are `TextEnum`s.

**`parsing.py`** — Pure transcript parsing, extracted from `indexer.py`: JSONL entries in, a `TranscriptFacts` value out (titles, tools/agents/skills, files, model usage, active time per day, the ordered event log). No DB or filesystem writes — the parsing boundary (DOMAIN.md invariant 4, alongside `topic_capture.py`'s tail-reader).

**`index_writers.py`** — The snapshot-table writers for one parsed transcript (A5 group 0, moved out of `indexer.py`): `write_snapshots(conn, owner, snapshots)` deletes and re-inserts the owner's tools, agents, skills, models, FTS content, files, activity, events, footprint, hook and guardrail rows inside `_upsert_session`'s transaction, from a `records.Snapshots`. `_parse_session` returns the frozen `records.ParsedSession`, which holds its `Snapshots`.

**`transcript_scan.py`** — The read-and-scan step every transcript parse shares (A2 group 0, moved out of `_parse_session`): `read_entries(path, label)` (the file's JSON lines, None when unreadable) and `scan(entries, correction_patterns)` (`scan_transcript`'s facts and the `Snapshots` built from them, format observations included).

**`project_identity.py`** — `resolve_project_identity` (a session's project id and display name from its cwd, F5) and the scratch-dir rule, moved out of `indexer.py` in A2 group 0.

**`index_stats.py`** — `db_stats(conn)`, the `sessions stats` overview behind `SessionIndexer.get_stats`.

**`format_shape.py`** — The format-drift canary's pure pass (A5 D2): `observe(entries, fallback_version, fallback_ts)` returns the entry types, subtypes, content-block types and field names (top level, `message`, `message.usage`) one transcript holds, as `records.FormatSighting`s per Claude Code version with first and last times. Imports only `records` and the stdlib; part of the parsing boundary (DOMAIN.md invariant 4).

**`subagent_shape.py`** — The subagent pure pass (A2 D2): `agent_calls` (a parent's `Agent`/`Task`/`Skill` calls joined to their results), `meta_from` (a child's `.meta.json` fields), `find_call` and `described` (which call started a child, and its type and description), `child_prompt` and `how_it_ended`. Imports only `records`, `text` and the stdlib; part of the parsing boundary (DOMAIN.md invariant 4).

**`footprint_shape.py`** — The context footprint's pure pass (A3 D2): `measure(entries)` returns a `records.Footprint`, the transcript's turns (one per distinct assistant message id with `usage`, `<synthetic>` skipped) and its pieces (each thing the model was sent, with its kind, name, UTF-8 size and the turn it first went into, placed by the `api-request` entries when the transcript has them; system prompt and tool definitions from `api-request-shape` entries). Imports only `records`, `text` and the stdlib; part of the parsing boundary (DOMAIN.md invariant 4). `transcript_scan.scan` calls it, and `write_snapshots` stores the result in `session_turns` and `session_footprint`.

**`hook_shape.py`** — The hook pure pass (A4 D2-D5): `runs(entries)` (hook runs from attachments and Stop summaries), `guardrails(entries, patterns)` (hook blocks and permission denials, with source and what the user did next) and `relabel(events, found)` (the event log with those results as `hook_block`/`denied`). `failed_results(entry)` is the one rule for which results count as failed; `parsing.py` logs its `error` events from it. Imports only `records`, `text` and the stdlib; part of the parsing boundary (DOMAIN.md invariant 4). `transcript_scan.scan` calls it after the friction counts are taken.

**`subagent_index.py`** — Indexing a session's subagent transcripts as its children (A2 D2, D4, D5): `child_files` (the `agent-<id>.jsonl` files beside the transcript, harness agents skipped), `children_due` (size, mtime and parser version, stats only), `parse_children` (before the session's upsert; archived children through `transcripts.readable(..., child=True)`) and `write_children` (inside it).

**`format_canary.py`** — The rest of the canary: the shipped known-value list (`format_known.txt`, package data, read by path so script mode finds it), `record` (writes a parse's sightings into `format_observations` inside the session upsert, under a savepoint, so a failed observation write never fails the session), and `sessions doctor format` (the listing opens the DB read-only; `--ack` writes `format_reviews` under `BEGIN IMMEDIATE`; neither migrates).

**`text.py`** — Shared user-text rules (F1), and the correction-phrase match (`is_correction`, N8 and A4): `classify_user_entry()` sorts a `user` entry into real prompt / slash command / skill body / system noise / compaction summary / interrupt / tool-result-only, and `clean_user_text()` strips harness wrappers. Used by `parsing.py`, `analyzer.py` and `topic_capture.py` so they all agree on what counts as a real turn.

**`search_filters.py`** — `Filters` (the shared WHERE builder), its whitelisted `CONDITIONS`, the project and period fragments (`PROJECT_MATCH`, `LAST_ACTIVE`, …), `period_cutoff` and the `--env` helpers (`env_name`, `env_matches`, `env_condition`), moved out of `search.py` in A2 group 0.

**`search.py`** — `SessionSearch` class. Pure SQL/FTS5 queries against the DB. FTS5 queries are sanitized via `_escape_fts_query()` — wraps tokens in double-quotes to prevent reserved-word crashes (AND/OR/NOT/NEAR).

**`analyzer.py`** — Two independent capabilities: (A) `get_context()` reads the raw JSONL file and extracts conversation exchanges around a search match; (B) `analytics()` runs pure SQL aggregations for time/tool/client stats. Cross-session synthesis isn't a direct-API CLI command here (removed per F7, fixes B8) — it's done in-session by Claude via the `session-index` skill, which spawns a subagent to read matching sessions and synthesize.

**`resume.py`** — The `sessions resume` card (N3), moved out of `cli.py` and `analyzer.py` in A1: `resume_command`, the `format_resume_*` helpers, `last_messages` (the card's raw-JSONL read of the last prompts and reply, which `format_resume_messages` wraps in `transcripts.readable`) and `env_label`, the `env:<name>` label `cli.py` and analytics print.

**`transcripts.py`** — A transcript as a plain file whether or not its source is still on disk (A1 D5). `readable(db_path, file_path)` is a context manager yielding the source if it exists, else its archive copy decompressed into a temp `<project-dir>/<session_id>.jsonl` with the source's mtime (deleted on exit), else `None`; an unmigrated or unreadable DB means no copy. `get_context`, the resume card and the indexer's rebuild wrap their existing calls in it, so no reader learns gzip. `archived_session` resolves `sessions index --session` to a copy when no source matches.

**`archive.py`** — The copy engine (A1 D1–D3). `sweep_session(conn, transcript, source_env, archive_dir)` brings one session's copies (transcript and sidecar folder) up to date: nothing when size and mtime are unchanged, an appended gzip member for a grown `.jsonl` whose last 4 KB still match, the old copy kept for a `.jsonl` that shrank, else a full copy streamed to a temp file and `os.replace`d. A per-copy `flock` covers file I/O, `BEGIN IMMEDIATE` only the row check and update (plus the landing `os.replace` for a full copy), and a copier lands only if the row is still the one it started from. Also recompression past 64 members, stale temp and orphan cleanup, and `rebuild_candidates`. Copies raw bytes only; it never parses them (DOMAIN.md invariant 4).

**`archive_store.py`** — The archive's on-disk format, imported by the other archive modules and importing none of them: `env_folder` (`<env>-<hash8>`), `open_copy` (the one reader, bounded to the row's `compressed_size`), `HashChain`, `file_lock`, private folder creation and `fsync_dir`, and `log_problems` for `<archive_dir>/.copy-errors.log` (last 200 lines).

**`archive_spawn.py`** — The hooks' background copier (A1 D4). `start_copy` resolves the DB and archive dir in the hook and `spawn_copy` starts `python archive_spawn.py copy --db=… --archive-dir=… --source-env=… -- <transcript>` by path, detached (`start_new_session`, stdio to `DEVNULL`, no wait). The child never resolves config, opens the DB `mode=rw` only if it exists and has `archive_files` (never creating or migrating it), prints nothing, and logs failures to the copy-errors log.

**`archive_admin.py`** — `sessions archive status` (one query plus a `stat` per transcript), `sessions archive verify` (re-reads each copy through `open_copy`, recomputes its hash chain and member count, compares an unchanged source; `--recompress` and `--repair` are the only paths that change the archive), and `prune` (A1 D8, opt-in via `archive_keep_days`). Neither command migrates; without `archive_files` the archive reads as empty.

**`topic_capture.py`** — Claude Code hook handler (stdin JSON → topic extraction → write to DB + `~/.claude/session-topics/{session_id}.txt`). Handles four hook events: `UserPromptSubmit` (every 10 exchanges), `PreCompact`, `PostCompact` (reads the payload's `compact_summary`), `SessionEnd`. No API calls — otherwise parses the last 3 user messages from JSONL directly. `PreCompact` and `SessionEnd` start a detached archive copy of their session (`archive_spawn.start_copy`, imported lazily; PreCompact copies the transcript only, SessionEnd starts it before its topic). `SessionEnd` also re-indexes that one session and prunes stale state and topic files left by sessions that never ended cleanly.

**`config.py`** — Configuration resolution with layered priority: function args → env vars → `~/.session-index/config.json` → defaults. Key paths: DB at `~/.session-index/sessions.db`, source sessions at `~/.claude/projects/`, topics dir at `~/.claude/session-topics/`. Auto-generates friendly project names from directory names if not configured. `config.json` is read once into a frozen `records.Config` (`records/settings.py`), checked against a table of field types: an unusable file counts as absent and a wrongly typed value falls back, each as one problem line that only `sessions` prints (`report_problems()`); the hook stays silent.

**`cli.py`** — Unified `sessions` entry point. Detects bare text (no subcommand) and routes it to `search`. Calls `config.ensure_indexed()` on every invocation — auto-backfills on first run. Each `_cmd_*` handler maps the namespace to its subcommand's frozen record (`records/args.py`) with `records.args_as` on its first line and reads only the record; `tests/test_cli_arg_records.py` checks every record against the parser and scans for namespace reads.

**`cli_tables.py`** — The table printers for `cost`, `friction` and `report memory` (A5 group 1, moved out of `cli.py`), and `format_cost`, the cost cell `analyzer.py`'s analytics breakdowns share.

**`cli_usage.py`** — The handlers for `cost`, `friction`, `tools`, `skills` and `files` (A2 group 0, moved out of `cli.py`), registered in `cli.HANDLERS`. They and `find` take `--agents` (A2 D7), which `SessionSearch(agents=True)` serves by filling each query's `{owner}` slot with the table's rows summed per session, children included.

**`agents_cli.py`** — `sessions agents <session>` (A2 D9): the session's subagents as a tree, nested under the agent that started each, from `SubagentSQL.children_of`. A resolved id that isn't a `sessions` row (a child key or an unknown full id) is an error.

**`footprint.py`** — The footprint's read side (A3 D7-D9): `load` (one session's turns and pieces as a `records.SessionFootprint`: growth, unexplained growth and the top piece groups of each segment between drops), `listed` (the default turn listing), `estimate` (bytes over `footprint_bytes_per_token`, rounded once, half up) and `totals` (`--by`, from the `_BY` whitelist map × `OWNER_FILLS["footprint"]`). A DB without `session_turns` reads as having no footprints; it never migrates.

**`footprint_cli.py`** — `sessions footprint <session>` and `sessions footprint --by <group>`, registered in `cli.HANDLERS`. `form_error` keeps the two forms and their flags apart; both open the DB read-only and print the note that pieces count once, when added.

**`hooks_cli.py`** — `sessions hooks [--name X]` (A4 D6): per hook name, runs, blocks and errors across sessions; with `--name`, its sessions and the commands that blocked or failed. Reads the DB read-only.

**`postmortem.py`** / **`postmortem_cli.py`** — `sessions postmortem <session>` (A4 D7): `load` builds a `records.Postmortem` for the session and its subagents; the CLI module prints it, one function per section. Reads the DB read-only; without the hook tables it asks for `sessions index`.

**`skill_inventory.py`** — `sessions skills --retired` (A4 D8): used names with no definition in a config directory, an installed plugin, a project they were used in, or `builtin_commands.txt` (package data, from the Claude Code commands page; add new built-ins there).

**`cli_args.py`** — The `sessions` argparse parser: `build_parser(handlers)` and the `type=` functions. `cli.main()` passes `cli.HANDLERS`.

## Configuration

Config file: `~/.session-index/config.json`

| Env var | Config key | Default |
|---|---|---|
| `SESSION_INDEX_PROJECTS` | `projects_dirs` (list) or `projects_dir` (string) | derived from `CLAUDE_CONFIG_DIR`, or `~/.claude/projects` + discovered `~/.claude-*/projects` |
| `SESSION_INDEX_DB` | `db_path` | `~/.session-index/sessions.db` |
| `SESSION_INDEX_TOPICS` | `topics_dir` | `~/.claude/session-topics` |
| `SESSION_INDEX_ARCHIVE` | `archive_dir` | `~/.session-index/archive` |

**Multi-environment support:** with no explicit config, `get_projects_dirs()` globs sibling `~/.claude-*/projects` directories itself (no shell integration required — this used to depend on a shell plugin exporting `SESSION_INDEX_PROJECTS`, now it's self-sufficient). `SESSION_INDEX_PROJECTS` still accepts colon-separated paths as an override when you want a different set than what's on disk:
```
SESSION_INDEX_PROJECTS=~/.claude-personal/projects:~/.claude-work/projects:~/.claude-bedrock/projects
```
Or use `projects_dirs` (list) in `config.json`. Single-path values work unchanged for backward compat.

Each session is tagged with an `env:<name>` label in results (derived from its source directory). Use `--env` on `recent`, `find`, and `analytics` to filter by environment — pass the name from the label exactly (`personal`, `claude` for the default `~/.claude`), a config dir path (relative paths and `~` are resolved), or `current` to resolve `CLAUDE_CONFIG_DIR`:
```bash
sessions recent --env personal
sessions recent --env current      # resolves CLAUDE_CONFIG_DIR
sessions find --week --env work
```

`archive_keep_days` (config file only) turns on pruning of archive copies whose source is gone; it must be a whole number of 1 or more, and unset keeps copies forever (README § Optional config file).

Every `config.json` key has one type (README § Optional config file); a wrongly typed value is ignored with a `sessions:` warning on stderr, and the hook stays silent.

Optional `clients` list and `project_names` dict (dir → friendly name) in the config file enable client attribution and custom display names.

## Releases

Versioning and CHANGELOG.md are automated by [release-please](https://github.com/googleapis/release-please) (`.github/workflows/release-please.yml`, config in `release-please-config.json` / `.release-please-manifest.json`). It reads Conventional Commits on `main` and maintains a standing "release PR" with the version bump and changelog. Merging that PR cuts the git tag and GitHub Release.

Commit messages must follow Conventional Commits (`feat:`, `fix:`, `chore:`, `feat!:` for breaking changes, etc.) — release-please ignores anything else. The `.githooks/commit-msg` hook checks this locally; enable it per the Setup section above.

## Claude Code Integration

**Skill** (`skills/session-index/SKILL.md`): Install to `.claude/skills/session-index.md`. Provides the conversational interface — Claude translates natural-language questions into CLI commands and presents results in prose.

**Hooks** (`hooks/settings-snippet.json`): Add to `~/.claude/settings.json` to enable live topic tracking. Hooks call `session-topic-capture` on `UserPromptSubmit`, `PreCompact`, `PostCompact`, and `SessionEnd`.

**LaunchAgent** (`launchagent/com.session-indexer.plist`): macOS LaunchAgent for background incremental indexing.
