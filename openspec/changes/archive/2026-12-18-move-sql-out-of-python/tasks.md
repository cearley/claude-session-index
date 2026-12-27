# Tasks

Work is test-first: write each test, watch it fail, then implement. After each group, run `uv run pytest` (441
tests at the start of the change), `just lint` on the touched files, and a ruff/pyright finding count compared with
`main`. Then get a code-reviewer pass and make one `refactor:` commit.

## 1. Schema and migrations (commit 1)

- [x] 1.1 Generate `tests/fixtures/pre_a0_schemas/<NN>_<commit>.sql` for every historical schema state (design D7)
  from `git worktree`s with temp `HOME`/`SESSION_INDEX_PROJECTS`. Verify there are 14 files (baseline plus steps
  1–13), and that the last one is structurally equal to what `main`'s `connect()` creates.
- [x] 1.2 Write `tests/test_schema_migrations.py` (fresh DB at latest version, steps don't re-run, a failed step rolls
  back and keeps the version, bootstrap infers the version, each pre-A0 fixture upgrades to the fresh schema with
  its rows intact, search connect doesn't change the schema, the short-id step runs once). Verify that they fail
  for the expected reason (no `session_index.schema`).
- [x] 1.3 Update `tests/test_session_accounting.py` (short-id tests reset `user_version` to 13) and
  `tests/test_friction_signals.py` (drop columns and reset `user_version` to 0), so they model a pre-step DB. Verify
  that they still pass on the old code, then on the new code.
- [x] 1.4 Add `session_index/sql/schema.sql` (the current DDL, with `source_env` in `CREATE TABLE sessions`, plus the FTS
  table) and `session_index/sql/migrations/0001…0013_*.sql`. Verify that `schema.sql` loads into an empty DB and
  matches `main`'s schema structurally.
- [x] 1.5 Add `session_index/schema.py`: `Step`, `STEPS`, `MigrationContext`, `migrate()`, bootstrap, and the
  short-id Python step (14), which moves `_migrate_short_project_ids` without its "any left?" check. Verify that
  `test_schema_migrations.py` passes.
- [x] 1.6 Make `SessionIndexer.connect()` call `schema.migrate`. Remove `_create_schema`,
  `_ensure_session_content_table`, the `table_info` guards and `_try_migrate_short_project_ids`, and drop
  `SessionSearch.connect()`'s `ALTER`. Verify that the full suite is green and that
  `grep -n "table_info\|ALTER TABLE" session_index/*.py` matches only `schema.py`'s detection.
- [x] 1.7 Add `[tool.setuptools.package-data]` for `sql/*.sql` and `sql/migrations/*.sql`. Verify that a built wheel
  (`uv build`) contains the files.
- [x] 1.8 Update `docs/DOMAIN.md` (Project section: the short-id migration is now step 14; schema versioning) and
  `CLAUDE.md` (architecture: `schema.py`, `sql/`). Verify that both name `user_version`.
- [x] 1.9 Ask the user to back up `~/.session-index/sessions.db`, then upgrade a copy of the live DB and compare its
  structure with a fresh install's. Verify the result and report it. Done 2026-12-18: backup
  `sessions.db.bak-pre-a0-20261218-161426` (integrity ok, 1833 sessions). Results on a /tmp copy:
  - The upgrade went from version 0 to 14 in 0.28 s. The structure equals a fresh install and integrity is ok.
  - Step 14 moved the 528 rows still on short ids (installed v1.0.0 predates full-path ids); `projects` went
    from 148 to 150 rows. Session and project ids are identical to `main`'s pre-A0 migration on the same copy.
  - A reconnect takes the fast path (0.006 s).

## 2. Fixed queries (commit 2)

- [x] 2.1 Write the loader test (a missing or extra `-- name:` raises; every query `EXPLAIN`s against a fresh schema)
  and watch it fail.
- [x] 2.2 Add `session_index/sql/__init__.py` (the loader) and the shared connect helper (`journal_mode`,
  `synchronous`, `busy_timeout`), used by every module that connects. Verify that the loader test passes.
- [x] 2.3 Move the fixed queries file by file (`indexer.sql`, `search.sql`, `analyzer.sql`, and `migrations.sql` for `schema.py`'s short-id step;
  `config.py` and `topic_capture.py` reuse `IndexerSQL`). Verify after each file that the full suite
  and the characterization tests pass.

## 3. Dynamic queries and Filters (commit 3)

- [x] 3.1 Write `Filters` tests and the slot `EXPLAIN` test (every whitelisted fragment, including `LAST_ACTIVE`,
  `PROJECT_KEY`, `PROJECT_LABEL`, `PROJECT_JOIN` and `PROJECT_MATCH`), and watch them fail.
- [x] 3.2 Add `Filters` (starting from `analyzer._analytics_filters`), replace `env_condition`'s `IN (?, ?, …)` with
  `json_each(?)`, and move `find()`, `cost()`, `activity()`, `friction()` and the analytics queries to slotted `.sql`.
  Verify that the full suite is green and that `find()`'s complexipy score drops (compare with `docs/TECH-DEBT.md`).
- [x] 3.3 Run the acceptance grep: no SQL keyword literals in `session_index/*.py` outside the whitelist maps. Update
  `docs/TECH-DEBT.md` (complexity numbers). Verify that `just lint` passes. Done 2026-12-18:
  - `find()` 19 → 1 (complexipy 9.0.0). `tests/test_sql_slots.py::test_no_sql_literals_outside_the_whitelist_maps`
    runs the acceptance scan; the remaining literals are in `PROJECT_MATCH`, `Filters.CONDITIONS` and
    `_FRICTION_BY`.
  - 604 tests pass (549 + 55 new). No touched file has more ruff, pyright or pylint findings than at old-history.
  - On a /tmp copy of the live DB, 33 CLI commands across find/recent/search/analytics/activity/cost/friction/
    audit/report gave byte-identical output from old-history and step 3.
  - `search()`'s role and automated clauses and `first_tool_audit`'s before-edit clause became fixed SQL with
    `(? IS NULL OR …)` / `(? = 0 OR …)` params. Their EXPLAIN QUERY PLANs differ from old-history's only by the extra
    filter subqueries; each driving access path is unchanged. `activity()`'s `sa.local_date` bounds are a
    whitelisted `{date_range}` slot (plain comparisons): code review caught that an `(? IS NULL OR …)` form
    lost the `idx_activity_date` range search and reordered the `GROUP_CONCAT` lists. Every `Filters`
    condition refers only to `s`, so it compiles in every template.

## Workflow follow-up

- Open the PR (`--repo cearley/claude-session-index`), after asking before the push. Leave release PR #3 open.
- After the PR merges: archive this change (`openspec archive move-sql-out-of-python`) and verify that
  `openspec/specs/database-schema/spec.md` exists.
