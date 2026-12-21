# Tasks

The work is test-first: write each test, watch it fail, then implement. `uv run pytest` and `just lint` must pass
on every commit. A size message whose count changed is regenerated in the same commit, with `--allow-growth` only
for that rewording; list each in the PR.

After each group:
- **Output check:** run `scripts/cli_compare.sh <previous commit>`. It must report IDENTICAL for every group. The
  comparison's DB snapshot holds no child rows, so search output doesn't change there either. Groups 3 and 5 add
  `agents` and `--agents`. Before them, `agents` is a bare-text search and `--agents` an argparse error, so their
  own new lines are read past.
- **Script mode:** check it for the commands the group changes.
- **Line ledger:** re-measure D11's ledger. A module that would end longer than its target stops the work, and the
  question goes back to the user.
- **Review:** get a code-reviewer pass.
- **Commit:** make one commit.

Tests use tmp projects dirs, a tmp DB and a tmp `archive_dir` (A1's autouse fixture in `tests/conftest.py`). No test
touches the real DB, config, archive or projects dirs. If a function over the complexity threshold other than
`_parse_session` and `format_result` needs changes, the work stops and the question goes back to the user.

## 0. Refactors (commit 0, `refactor:`)

- [x] 0.1 Add `records.Snapshots` (D3). Move `ParsedSession`'s per-session-table fields into it, and change
  `index_writers.write_snapshots(conn, owner_key, snapshots)`. Verify that the indexing tests pass and the
  comparison reports IDENTICAL.
- [x] 0.2 Split `indexer._parse_session` into `_read_entries`, `_scan` and the session-only part (D3). Verify:
  - each part is under 15;
  - `_parse_session` leaves `lint-baseline.json`'s complexipy list;
  - `indexer.py` doesn't grow.
- [x] 0.3 Split `cli.format_result` under 15, with characterization tests first if the hit-card tests don't cover
  each branch. Verify that it leaves the baseline.
- [x] 0.4 Move `Filters` and its helpers to `session_index/search_filters.py`, re-exported from `search.py` by
  name, with the script-mode import pattern. Move `get_context`'s session lookup into `transcripts.py`. Move
  `_cmd_tools`, `_cmd_skills`, `_cmd_files`, `_cmd_cost` and `_cmd_friction` to `cli_usage.py`, and the
  project-identity helpers and `get_stats` out of `indexer.py` (D11). List
  every query in `sql/*.sql` that reads a per-session table without joining `sessions`, in the PR description, for
  group 2's D7 filter.
- [x] 0.5 Update `docs/TECH-DEBT.md` (the two functions leave its list) and CLAUDE.md's architecture list
  (`search_filters.py`, `cli_usage.py`, `project_identity.py`, `index_stats.py`).

Group 0 results:
- **Deviation:** the read and scan went to a module, `transcript_scan.py` (`read_entries`, `scan`), not `indexer`
  methods, so `subagent_index` can share them without importing `indexer`.
- **Deviation:** the moved names aren't re-exported from `search.py` and `indexer.py`. Pyright and ruff call an
  unused re-export an error, so callers import from `search_filters` and `project_identity` directly.
- **New modules:** `cli_usage.py` (handlers `cmd_cost`, `cmd_friction`, `cmd_tools`, `cmd_skills`, `cmd_files`),
  `project_identity.py`, `index_stats.py`, `search_filters.py` (`like_contains`, `like_literal` and
  `window_cutoff` are now public).
- **Lines:** `indexer.py` 725 → 614, `cli.py` 814 → 694, `search.py` 734 → 556, `analyzer.py` 616 → 587,
  `parsing.py` 571 (unchanged). After review: `search.py` 545 (`SessionSearch.stats` calls `index_stats.db_stats`, dropping a broken script-mode fallback).
- **Complexity:** `_parse_session` 24 → 2 and `format_result` 16 → 7; both leave the complexipy list (8 → 6).
  The baseline went from 618 findings to 535, rewritten with `--allow-growth` only for the four size-message
  rewordings.
- **Queries that read a per-session table without joining `sessions`** (for 2.4): `indexer.sql` `count_tools`,
  `count_agents` and `top_tools`; `search.sql` `top_tools`, `top_skills`, `files_in_session` and
  `search_content`.
- **Checks:** 1163 tests pass. The comparison against `a0ae3d2` is IDENTICAL (76 outputs; `plain/67` exits
  nonzero on both sides). Script mode works for `index`, `stats`, `tools`, `skills`, `files --session`, `cost`,
  `friction`, `recent`, `find`, `context` and `analytics`.

## 1. Shapes and the pure pass (commit 1, `feat:`)

- [ ] 1.1 Record the subagent file shapes in DOMAIN.md, from the survey in design.md Context:
  - location, metadata keys, id forms and the harness prefixes;
  - entry fields;
  - the parent's `Agent` call and result;
  - teams.

  Add a **Subagent** entity section for `session_subagents`, and the owner-key rule for the per-session tables'
  `session_id` column, with foreign keys staying off. Record the 115 orphan folders and why they aren't indexed.
  Extend invariant 3 with the new table.
- [ ] 1.2 Add test fixtures under `tests/fixtures/subagents/`: one session with
  - a metadata child;
  - a no-metadata child linked through `toolUseResult.agentId`;
  - a nested child (`parentAgentId`);
  - a forked-skill child linked through a `Skill` call;
  - a child whose first entry is an `attachment`;
  - a child stopped by the user (`stoppedByUser`);
  - a team child;
  - a failed child (`is_error` result);
  - an unlinked child;
  - the three harness files;
  - the non-agent files (`.meta.json`, `.forked-skill.json`, `model-calls/`);
  - an orphan folder with no session transcript.

  They are built from the real shapes with made-up content.
- [ ] 1.3 Add `records/subagent.py`: `AgentEnd` (`TextEnum`), `AgentCall`, `AgentMeta`, `ParsedChild`,
  `AgentRef`, and the `sessions agents` row record.
- [ ] 1.4 Add `session_index/subagent_shape.py` (D2): `agent_calls`, `child_prompt` and `how_it_ended`, pure.
  Write tests for "How a child links to its parent", "How a child ended" and "Prompt cut".

## 2. Indexing children (commit 2, `feat:`)

- [ ] 2.1 Add schema step 17 (`0017_session_subagents.sql`, `schema.sql`, `schema.STEPS`), `sql/subagent.sql`
  (`SubagentSQL`), and the records checks in `tests/test_records.py`. The migration tests cover step 17 on a
  step-16 DB.
- [ ] 2.2 Add `session_index/subagent_index.py` (D2, D4): `child_files`, the metadata read, the due check, and
  `index_children`, which parses each due child before the session's upsert and writes its row and snapshots
  inside the upsert's `try`, before the commit (D4). It takes the recorded transcript path. Call it from
  `_index_file`, `index_session` and `_reparse`, and carry child errors in `IndexOutcome`. Add the test that
  `connect()` leaves foreign keys off. Write tests for "Which subagent transcripts are
  indexed", "Nested agents and teams", "What a child row records", "Children follow their session's re-parse"
  (except the archive scenario) and the hook scenario, in module and script mode.
- [ ] 2.3 Archive rebuild of children (D5): `transcripts.readable(..., child=True)` and the session's archived
  child files from `ArchiveSQL.session_files`. Write the "Child rebuilt from the archive" test, and one that
  every other `readable` caller still refuses a sidecar row.
- [ ] 2.4 Add the D7 session-only condition to every query listed in 0.4, `search_content` included (also under
  `--include-automated`). Write the "Children are not sessions" test: index the fixture set with and without its
  child files, and compare every `cli_compare` command except search, `doctor format` and `archive status`/`verify`
  (D7). Search, at this point, must also print the same with and without the child files. Also write the activity-reporting "Child time not counted" test.
- [ ] 2.5 Format canary: a child's parse calls `format_canary.record` with its key as the sample. Add the values
  today's subagent transcripts hold to `format_known.txt`, and print a child sample as D10 says. They are found by a read-only `format_shape.observe`
  run over the files, with the list reviewed in the PR. Write the "Child values recorded" test.
- [ ] 2.6 Bump `PARSER_VERSION` to 17, with the "Upgrade to version 17" test. On a tmp copy of the live DB (every
  `SESSION_INDEX_*` variable set to tmp paths except the projects dirs, which are read-only), time one pass and
  record the child count.

## 3. `sessions agents` (commit 3, `feat:`)

- [ ] 3.1 Add `SubagentSQL.children_of`, its record and `tests/test_records.py` coverage.
- [ ] 3.2 Add `session_index/agents_cli.py` (D9), which checks that the resolved id is a `sessions` row, the `agents` subparser in `cli_args.py`, its args record, and
  registration in `cli.HANDLERS`. Write the tests for "The agents tree" and its empty and unknown cases, in module
  and script mode.

## 4. Search (commit 4, `feat:`)

- [ ] 4.1 Change `search_content` and `SessionSearch.search` (D8): the owner mapping, one match per owner in SQL
  (`ROW_NUMBER`), the automated filter through the owner, `--mine`, and `SearchHit.agent`. The Python dedupe and
  overfetch go. Write the session-search
  delta's tests.
- [ ] 4.2 Add the hit card's agent line in `format_result` and `--context` through the child key. Verify that
  `analyzer.py` and `cli.py` don't grow.

## 5. `--agents` (commit 5, `feat:`)

- [ ] 5.1 Add the `{owner}` slot and its whitelisted fragments (D7's table, one fill per query). Fill it in `cost`,
  `friction`, `tools`, `skills`, `files` and `find --file`, and add every new fill to `tests/test_sql_slots.py` and
  `tests/test_records.py`.
- [ ] 5.2 Add the `--agents` flag to those subparsers and their args records (`tests/test_cli_arg_records.py`).
  Write the tests for usage-signals, files-touched and "Tool and skill totals with --agents".

## 6. Live check and wrap-up (commit 6, `docs:`)

- [ ] 6.1 On a tmp copy of the live DB and archive (every `SESSION_INDEX_*` variable set, `env -u
  CLAUDE_CONFIG_DIR`, projects dirs read-only), run a pass. Then:
  - check the roadmap's acceptance: pick one real multi-agent session, and check that `sessions agents <id>` lists
    every non-harness file in its `subagents/` folder with plausible counts;
  - search for a term found only in one of its subagent transcripts, and check that it returns that session with
    the agent line;
  - time a search for a common term against the same search before the pass (D8);
  - check that `sessions activity` and `sessions stats` match the copy from before the pass, apart from the
    re-parse.

  Record the numbers in this file.
- [ ] 6.2 Update the docs:
  - README: `sessions agents` (and `sessions search agents` for the bare word), `--agents`, and search covering
    subagents, plus the downgrade note;
  - `skills/session-index/SKILL.md`: when to offer `sessions agents`;
  - CLAUDE.md: modules, table count and test count;
  - the roadmap: A2 done, with its PR.
- [ ] 6.3 Run `openspec validate subagent-transcripts --strict`, the full suite, `just lint` and a final
  comparison against the commit before group 0.
