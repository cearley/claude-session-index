# Proposal

## Why

About 100 `execute` calls in `session_index/*.py` carry SQL inline. There are three kinds: the schema plus about 20
`PRAGMA table_info`-guarded `ALTER TABLE` migrations, fixed queries, and dynamic queries built with
f-strings. A1–A4 add tables and queries, so the pattern has to be settled first (Phase 4 item A0,
`docs/2026-12-tool-comparison-and-phase-4-roadmap.md` §4, approved 2026-12-18; its design decisions are settled).

## What Changes

Three steps, one `refactor:` commit each:

1. **Schema and migrations.** The DDL moves to `session_index/sql/schema.sql`. Every historical schema change becomes
   one ordered migration step, either a `.sql` file (`sql/migrations/NNNN_<name>.sql`) or a registered Python
   function, tracked by `PRAGMA user_version`. A one-time bootstrap works out an unversioned DB's version from its
   tables and columns. The short-id project migration becomes a Python step that runs once instead of being checked
   on every connect. The `table_info` guards go away, and so does `SessionSearch.connect()`'s `ALTER TABLE`: read
   paths no longer change the schema. `pyproject.toml` ships the `.sql` files as package data.
2. **Fixed queries.** These move to `.sql` files with `-- name:` headers, read by a small stdlib loader
   (`session_index/sql/__init__.py`) that fails at load time on a missing or extra name. Connection-setup PRAGMAs go
   into one shared connect helper.
3. **Dynamic queries.** Base SELECTs go into `.sql` files with named slots, filled only from whitelisted fragments.
   A shared `Filters` helper builds WHERE clauses, and variable-length lists use `json_each(?)`.

No runtime dependencies are added, and CLI output does not change.

## Capabilities

### New Capabilities
- `database-schema`: how the index database's schema is created, versioned and upgraded in place, and which
  connections may change it.

### Modified Capabilities
- `session-metadata`: "Short project ids migrate without the transcript". It now runs once, as a versioned
  migration step, instead of as a check on every open.

## Impact

- Code: `session_index/indexer.py` (schema, migrations, fixed queries), `search.py` and `analyzer.py` (fixed and dynamic
  queries), `topic_capture.py` and `config.py` (fixed queries). New: `session_index/schema.py` and `session_index/sql/`.
- Packaging: `[tool.setuptools.package-data]` for `sql/*.sql` and `sql/migrations/*.sql`.
- Data: existing `sessions.db` files upgrade in place on the first writer connect after install, and no re-index is
  needed. Migrated and fresh DBs match structurally (same tables, columns, indexes), but not textually: SQLite
  records `ALTER TABLE ADD COLUMN` columns at the end of the stored `CREATE TABLE`.
- Tests: new migration, bootstrap and pre-A0 fixture tests, plus a test that runs `EXPLAIN` on every query. The
  short-id and friction-column tests now start from an unversioned or earlier-version DB, because a fresh DB is
  already at the latest version.
- Out of scope: A1–A7, and the split-role search open item (`docs/TECH-DEBT.md`).
