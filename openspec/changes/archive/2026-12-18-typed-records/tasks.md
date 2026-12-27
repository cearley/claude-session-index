# Tasks

The work is test-first: write each test, watch it fail, then implement. `uv run pytest` and `just lint` must pass
on every commit. After each group:
- run the 36-command old-vs-new CLI comparison from A0b, on /tmp copies of one DB snapshot, back to back, and
  delete the copies;
- get a code-reviewer pass;
- make one commit (`refactor:` unless noted).

Tests point `SESSION_INDEX_PROJECTS` at an empty tmp dir and never touch the real DB. Under D5, any other function
over the complexity threshold that needs changes stops the work, and the question goes back to the user.

## 1. Records module, mapping and enums (commit 1)

- [x] 1.1 Write `tests/test_records.py`:
  - `row_as` builds a record from a matching row;
  - it raises `ValueError` naming the missing and extra columns;
  - `rows_as` maps a cursor.

  Watch it fail, then add `session_index/records.py` with `row_as`/`rows_as` (D1, D2). Verify: the tests pass, and
  `tests/test_sql_loader.py::test_script_mode_imports_and_indexes` passes.
- [x] 1.2 Write the `TextEnum` test (D4): `str()`, `format()` with a width, an f-string, `==` with the plain
  string, and `json.dumps` all give the value, on the project's Python and on 3.10 (`uv run --python 3.10
  --no-project`, which doesn't touch `.venv`). Watch it fail, then add `TextEnum`.
- [x] 1.3 Capture today's `--help` for each subcommand, and the error text for an invalid `--by`/`--format`, as test
  expectations (D4). Verify: they pass on the unchanged code, and they keep passing through group 3.

## 2. Column-only queries and extras in `search.py` (commit 2)

- [x] 2.1 Add the column check (D2): for each covered query and template fill, `cursor.description` on a fresh
  schema equals the row record's fields. Add it with the first records and watch it fail before each record
  exists. Verify: renaming a column alias in a scratch edit fails it.
- [x] 2.2 Records for `recent`, `topics`, `session_header`, `first_tool_audit` and `memory_report`. Split
  `tools_usage`, `skills_usage` and `files_usage` into one method per shape (D3), each with its record. Update
  `cli.py`'s read sites and the tests that assert dicts (D9). Verify: the suite passes, the characterization tests
  pass unchanged, and the CLI comparison is identical.
- [x] 2.3 `search()` → `SearchHit` and `find()` → `FoundSession` (D3). `get_stats()` → `DbStats | StatsUnavailable`
  with `DateRange` (D3, D7). Verify: `test_stats` and the search and find characterization tests are unchanged.
  Then measure the pyright total and set A0c's target in this file before group 3.

  Measured after group 2: pyright 1,385 (from 1,643 at A0b; group 2 removed 258). The findings left in the
  code groups 3–5 retype come to roughly 300 (cost, friction and activity in `search.py` and `cli.py`, about 80;
  `analyzer.py`'s result building and formatters, about 150; `TranscriptFacts` and its readers in `parsing.py`
  and `indexer.py`, about 80). Most of the rest come from untyped `args`, JSONL entries and config, which A0c
  doesn't touch. **Target: pyright ≤ 1,150 after group 6.** Result: 914.

## 3. Variable-shape queries and enums in use (commit 3)

- [x] 3.1 Split `_add_estimated_cost` into the pure `estimate_costs` (D3), and call it from `cost()` and from
  `analytics()`'s current dict code. Verify: `test_cost_query.py` and the analytics tests pass unchanged.
- [x] 3.2 `cost` and `friction`: alias the grouping column as `label` and `_key` as `group_key`, and update the
  `order_by` fragments. Add `CostRow`/`CostLine` and the friction record, and use `CostGrouping`/`FrictionGrouping`
  in the handlers. Verify:
  - `test_cost_query.py`, `test_friction_signals.py` and the slot tests pass;
  - the 1.3 help and error tests still pass;
  - the CLI comparison of every `--by`, with and without a price table, is identical.
- [x] 3.3 `activity`: both dimension columns are always selected, an unselected one as `NULL AS …`. Add the record
  and `to_json(dims)` (D3, D6), and `ActivityDim` and `ActivityFormat`. Verify: `test_activity_json` passes, and an
  old-vs-new `sessions activity --format json` (and csv, md, freshbooks) for each `--by` gives identical bytes.

## 4. `analyzer.py` (commit 4)

- [x] 4.1 `analytics()` → `Analytics` (D7), using `estimate_costs`. `get_context()` → `Context | ContextError`.
  `last_messages()` and `extract_exchanges()` → records. Update `format_analytics`, `format_context` and `cli.py`
  under D5, with no renames. Verify:
  - those functions' complexipy scores don't rise (`just lint`);
  - the analytics and context characterization tests pass;
  - the CLI comparison is identical.

## 5. Transcript facts (commit 5) and hook state (commit 6, `fix:`)

- [x] 5.1 `TranscriptFacts` becomes frozen, with `ModelUsage`, `FileTouch`, `Event` and `EventKind` (D8). Update
  `indexer.py`'s reads. Verify:
  - `scan_transcript`'s complexipy score doesn't rise;
  - the indexing tests pass;
  - `sessions index --backfill` into a /tmp DB from the fixture projects gives the same rows as before (dump and
    diff every table, then delete the DB).
- [x] 5.2 Write `test_non_object_state_file_reads_as_empty`, covering a state file holding `[]` and an `exists()`
  that raises `OSError`. Watch it fail, then fix `load_state`. This is its own `fix:` commit, because it changes
  behavior and adds a spec requirement. Verify that the topic-capture spec delta's Source lines all pass.

## 6. Wrap-up (commit 7, `docs:`)

- [x] 6.1 Regenerate `lint-baseline.json`. Use `--allow-growth` only for rewordings, and list them in the PR.
  Verify that the pyright total meets the target set in 2.3, and record it in the roadmap's A0c entry.
- [x] 6.2 Mark A0c done in the roadmap. Remove the `load_state` row from `docs/TECH-DEBT.md`, and update
  `docs/TYPES.md`'s worked example to "as it is now". Update CLAUDE.md (architecture: `records.py`, shipped as the `records/` package; test counts).

## Workflow follow-up

- Ask before pushing, then open one PR (`--repo cearley/claude-session-index`). Leave release PR #3 open.
- After the PR merges, archive this change and check that the topic-capture requirement landed in
  `openspec/specs/topic-capture/spec.md`.
