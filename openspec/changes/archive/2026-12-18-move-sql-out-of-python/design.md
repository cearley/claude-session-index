# Design

## Context

See proposal.md for the motivation. The settled design decisions are in
`docs/2026-12-tool-comparison-and-phase-4-roadmap.md` §4 A0 ("Design decisions (2026-12-18 …)"). This document
records only how they are carried out, and doesn't reopen them.

Current state, step 1's starting point:

- `SessionIndexer._create_schema()` runs one `executescript` of `CREATE … IF NOT EXISTS`. Then
  `_ensure_session_content_table()` drops and recreates a pre-N1 FTS table, and 13 `PRAGMA table_info`-guarded
  `ALTER TABLE` groups add columns. All of this runs on every `connect()`.
- `_try_migrate_short_project_ids()` runs after that on every `connect()`, starting with a "do any short ids remain?"
  `SELECT`. It defers on a lock: busy timeout `migration_timeout`, then rollback.
- `SessionSearch.connect()` adds `source_env` if it's missing (a read path changing the schema).
- `source_env` isn't in the `CREATE TABLE`. Even fresh DBs get it from the `ALTER`.

Reconstructed from `git log` of `indexer.py`, the schema's history is:

| # | Commit | Change | Detected by |
|---|---|---|---|
| — | old-history | original: `sessions`, `session_topics`, `session_tools`, `session_agents`, FTS `session_content(session_id, content)` | (baseline) |
| 1 | old-history | `sessions.source_env` | column |
| 2 | old-history | `sessions.parser_version` | column |
| 3 | old-history | `session_skills` table, `sessions.compaction_count` | column |
| 4 | old-history | `sessions.active_minutes`, `active_days` | column |
| 5 | old-history | `projects` table, `sessions.project_id`, `cwd`, `git_branch`, `cc_version`, `entrypoint` | column |
| 6 | old-history | `session_models` table, `sessions.message_count` | column |
| 7 | old-history | `sessions.machine` | column |
| 8 | old-history | FTS `session_content` rebuilt with a `role` column (N1) | FTS column |
| 9 | old-history | `session_files` table + 2 indexes | table |
| 10 | old-history | `sessions.is_automated` | column |
| 11 | old-history | `session_activity` table + index | table |
| 12 | old-history | `session_events` table + index | table |
| 13 | old-history | `sessions.interrupts`, `tool_errors`, `ask_user_questions`, `corrections` | column |
| 14 | old-history | short-id → full-path `project_id` (data) | never: always runs once |

Before A0, every connect applied every missing step, so any real DB's schema is one of these prefixes.

## Goals / Non-Goals

**Goals:**
- Step 1: `user_version`-tracked migrations, a bootstrap for unversioned DBs, and no `table_info` guards or
  schema-changing reads.
- Steps 2–3: no `SELECT`/`INSERT`/`UPDATE`/`DELETE`/`CREATE`/`ALTER` literals left in `session_index/*.py` except
  whitelisted slot fragments.

**Non-Goals:**
- Down-migrations or rollback to an earlier schema. Restoring a backup is the rollback.
- Making migrated DBs textually identical to fresh ones (column order, stored `CREATE` text).
- Upgrading the schema from read paths. A DB that only readers ever open stays at its current version until the next
  writer connect, as it does today for every column except `source_env`.
- Changing `PARSER_VERSION` handling (it's about parsing, not schema).

## Decisions

**D1. Module layout.** Step 1 adds `session_index/schema.py` (step list, runner, bootstrap) and the data files
`session_index/sql/schema.sql` and `session_index/sql/migrations/NNNN_<name>.sql`. Files are read with
`importlib.resources.files("session_index") / "sql" / …`, so `sql/` doesn't have to be a package until step 2 adds
the loader as `sql/__init__.py`. Alternative: putting the runner in `sql/__init__.py` now. Rejected, because that
mixes the step-2 query loader with migration logic.

**D2. One ordered step list.** `STEPS` is a tuple of `Step(version, name, sql_file | func, applied)`, with versions
1..14 as in the table above. Each `.sql` step is the exact DDL its commit added (`ALTER TABLE … ADD COLUMN …`,
`CREATE TABLE IF NOT EXISTS …`, `CREATE INDEX IF NOT EXISTS …`; step 8 is `DROP TABLE IF EXISTS session_content` plus
the new `CREATE VIRTUAL TABLE`). A Python step is a function `(conn, ctx) -> None`. Here `ctx` is a small
`MigrationContext` with the `resolve_project` callable (`SessionIndexer._resolve_project_display`), so `schema.py`
doesn't import the indexer.

**D3. Fresh vs existing.** On connect, `migrate(conn, ctx)` reads `PRAGMA user_version`:
- `0` and no `sessions` table: fresh. Run `schema.sql` and set `user_version = LATEST` in one transaction. The
  Python data step is skipped, because there's no data to rewrite.
- `0` with a `sessions` table: unversioned (pre-A0). Bootstrap: `version = the longest prefix of STEPS whose
  applied(conn)` is true, then record it. A Python step's `applied` is always false. It's idempotent, so running it
  once on a DB that never had short ids costs one pass.
- Then run every step with `version > user_version`, in order.

`schema.sql` describes the latest schema directly, including `source_env` in the `CREATE TABLE`. Detection uses
`PRAGMA table_info(<table>)` (columns; empty for a missing table, and works on FTS5 tables), which the decisions
exempt as a schema check that belongs in the bootstrap. So there are no `SELECT … sqlite_master` literals.

**D4. Transactions.** Each step runs as `BEGIN` → step body → `PRAGMA user_version = N` → `COMMIT`. On an exception it
rolls back, and since `user_version` lives in the DB header and is transactional, the version stays where it was.
SQL files are split into statements with `sqlite3.complete_statement` and run with `execute`, because
`executescript` commits any open transaction before it runs (the legacy transaction control that Python 3.10–3.14
uses by default). That would make a step non-atomic. A new DB's `schema.sql` goes through the same path.
Alternative: a `user_version` bump at the end of each `.sql` file. Rejected, because versions would be duplicated
in file names and file bodies.

**D5. Lock handling.** `migrate` runs in passes. Each pass is one transaction: `BEGIN IMMEDIATE` (take the write lock
first), then read `user_version` under the lock, then do one thing: create the fresh schema, or apply the next
step (for an unversioned DB, the step after its inferred version, in the same transaction, so a failure leaves
version 0 and the next connect infers again). Then set the version and commit. Reading the version only while holding the lock
means two writers upgrading at once can't act on a stale version. Before, writer B could stamp its inferred 12 over
writer A's 14 and then fail on a duplicate column on every later connect (found in review, see
`test_concurrent_bootstrap_does_not_move_the_version_back`). Taking the lock up front also avoids WAL's
BUSY_SNAPSHOT on a read-then-write step. An unlocked fast path returns at once when the version is already latest.
Before locking, a pass peeks: when every step still to run `defers_on_lock` (in practice only step 14, the case of
a current pre-A0 DB), the lock wait is `ctx.lock_timeout`, and a "locked" error ends the migration for this connect
with nothing changed. Otherwise the normal busy timeout applies and the error propagates, as the `ALTER`s did,
because the indexer can't write rows against a schema that's behind. The peek is safe without the lock: versions
only move forward, so a stale peek can only make the pass stricter.

**D5a. Unrecognized schemas.** After inferring version `v`, the bootstrap checks that no step after `v` is already
applied. If one is (a DB last opened by an unmerged branch, or a hand edit), it raises a `RuntimeError` naming the
steps, instead of failing on an `ALTER` on every connect. A `user_version` newer than this release knows (after a
downgrade) prints a warning to stderr and leaves the DB untouched.

**D6. Removing the old paths.** `_create_schema`, `_ensure_session_content_table`, the 13 guards,
`_try_migrate_short_project_ids` and the short-id "any left?" `SELECT` are removed. `SessionSearch.connect()` loses
its `ALTER`. `SessionIndexer.connect()` keeps its connection PRAGMAs (step 2 moves them into the shared connect
helper) and calls `schema.migrate`.

**D7. Fixtures.** `tests/fixtures/pre_a0_schemas/<NN>_<commit>.sql` holds the `.schema` dump a fresh install at each
historical commit produced. They're generated once by running `SessionIndexer(...).connect()` from a `git worktree`
of that commit, with `HOME` and `SESSION_INDEX_PROJECTS` pointed at temp dirs. They're checked in, so tests don't
need git. The test is parametrized over all of them: load the dump, insert a session row, open it with the indexer,
then compare to a fresh DB. The comparison is structural: the set of tables, `PRAGMA table_xinfo` rows as sets of
`(name, type, notnull, dflt_value, pk)`, and `PRAGMA index_list`/`index_info`.

**D8 (steps 2–3, recorded here for the task list).** The loader follows the roadmap: `-- name:` headers, one
annotated `str` attribute per query, and a mismatch raises at import. Dynamic queries use named slots filled from
whitelist maps, with values always passed as `?`. The shared `Filters` helper starts from
`analyzer._analytics_filters`, and lists use `IN (SELECT value FROM json_each(?))`. One test `EXPLAIN`s every named
query, with each slot filled by every whitelisted fragment.

## Risks / Trade-offs

- [The historical order in the table is wrong, so the bootstrap undercounts and then re-runs an `ALTER ADD COLUMN`
  → "duplicate column"] → The fixtures come from real commits, so every historical prefix is tested.
- [Short ids reappear after step 14 has committed (for example, an older install writes to the same DB)] → Accepted,
  as the settled decision. A re-parse from the transcript gives the row a full-path id anyway, and the spec scenario
  "Runs only once" makes the behavior explicit.
- [A read-only user (no LaunchAgent or hook) upgrades the package, and a query selects a column their DB lacks] →
  The same exposure as today for every column except `source_env`, which every DB since June 2026 already has.
  `sessions index` (or any writer) upgrades it.
- [An `executescript` transaction quirk commits partway] → `test_failed_step_rolls_back_and_keeps_version` injects
  a failing step and checks that neither the DDL nor the version persisted.

## Migration Plan

1. Install. The first writer connect (`sessions index`, the LaunchAgent or the SessionEnd hook) bootstraps:
   `user_version` 0 → 13 for a current DB, then step 14 runs once.
2. The user backs up `~/.session-index/sessions.db` before step 1 touches the live DB. After the upgrade, compare
   its structure with a fresh install's using the same structural comparison the fixture test uses.
3. Rollback: restore the backup and reinstall the previous version. Pre-A0 code ignores `user_version`, and its
   guards are no-ops on an upgraded DB, so even without the backup a downgrade keeps working.
