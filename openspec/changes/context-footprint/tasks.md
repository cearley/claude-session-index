# Tasks

The work is test-first: write each test, watch it fail, then implement. `uv run pytest` and `just lint` must pass
on every commit. A size message whose count changed is regenerated in the same commit, with `--allow-growth` only
for that rewording; list each in the PR.

After each group:
- **Output check:** run `scripts/cli_compare.sh <previous commit>`. It must report IDENTICAL for every group. It
  runs only existing commands (an old ref has no `footprint`), so `footprint` itself is checked by its tests and by
  task 8.1.
- **Script mode:** check it for the commands the group changes.
- **Review:** get a code-reviewer pass.
- **Commit:** make one commit.

Tests use tmp projects dirs, a tmp DB and a tmp `archive_dir` (A1's autouse fixture in `tests/conftest.py`). No test
touches the real DB, config, archive or projects dirs. Live checks run on a copy of the DB with every
`SESSION_INDEX_*` path set to tmp paths. If a function over the complexity threshold other than
`cli_args.build_parser` needs changes, or `parsing.py`, `search.py`, `cli.py` or `indexer.py` would grow beyond
registration, the work stops and the question goes back to the user. Registration in `cli.py` is four lines: the
`SUBCOMMANDS` entry, the `HANDLERS` entry, and the import in each of the two import branches.

## 0. Refactors (commit 0, `refactor:`)

- [x] 0.1 Split `cli_args.build_parser` into helpers of at most 35 statements each, with no change to the parser
  (D10). Verify: `tests/test_cli_arg_records.py` and `tests/test_cli_help.py` pass, the comparison reports
  IDENTICAL, `--help` for every subcommand is byte-identical before and after, and the PLR0915 entry for
  `cli_args.py` is gone from `lint-baseline.json` (rewritten without `--allow-growth`).
- [x] 0.2 Move `search.py`'s `_OWNER` fills to `search_filters.py` as a public map (D8). Verify the comparison
  reports IDENTICAL and `search.py` shrinks.

## 1. Survey and shapes (commit 1, `docs:`)

- [x] 1.1 Re-run the survey over every live transcript in all environments, read-only (design § Context), and record in
  DOMAIN.md: when `rendered` and `api-request-shape` appear, which attachment types carry `rendered`, whether
  the last `api-request` since the previous turn is each turn's own (checked against `api-request-blob`, D4's
  risk), the meta-entry field counts behind D6, and the bytes-per-token median and quartiles.
  Verify: the numbers are in DOMAIN.md with the date and file count; if the median moved outside 2.2–2.7, the
  default in design D7 and the spec's default scenario are changed in this commit.

## 2. The pure pass (commit 2, `feat:`)

- [x] 2.1 Add `records/footprint.py` (`Turn`, `Piece`, `Footprint`, `PieceKind`) and
  `session_index/footprint_shape.py::measure` (D2, D3), with turns only. Verify the spec's "Turns and context size"
  scenarios in `tests/test_footprint_shape.py`.
- [x] 2.2 Add pieces and their assignment (D3, D5, D6). Verify the spec's "Footprint pieces and the turn they go
  into", "Which turn a piece goes into", "Kinds of …" and "Inline reminders and what isn't measured" scenarios,
  each meta rule with a fixture shaped like a real entry (field set and text copied from a live transcript, with
  the text shortened).
- [x] 2.3 Add request shapes (D4). Verify the spec's "Fixed overhead from request shapes" and "Changes of request
  shape" scenarios, plus a turn whose shape hash is undefined getting no shape pieces and a turn whose request
  has a non-main `querySource` getting its shape.
- [x] 2.4 Check the parsing boundary: `footprint_shape` imports only `records`, `text` and the stdlib, and every
  function in it is under the complexity threshold. Verify with
  `tests/test_footprint_shape.py::test_footprint_shape_imports_only_records_text_and_stdlib` (as
  `test_subagent_shape.py` has) and `just lint`.

## 3. Storage (commit 3, `feat:`)

- [ ] 3.1 Add schema step 18 (`sql/migrations/0018_context_footprint.sql`, not deferred) and the two tables in
  `schema.sql` (D1). Verify `tests/test_schema_migrations.py`'s fresh-DB-equals-migrated-DB and step-order checks
  pass.
- [ ] 3.2 Put `measure`'s result on `Snapshots.footprint` in `transcript_scan.scan`, and write both tables in
  `index_writers.write_snapshots`. Verify: a fixture session and its child both have turns and pieces under their
  own keys, and a re-index replaces rather than duplicates them. Add the two tables to the table lists of
  `tests/test_index_rows_golden.py` (regenerating `index_rows_golden.json`), `tests/test_subagents_not_sessions.py`
  and the session-archive "rows in every table equal" test, and check each still passes.
- [ ] 3.3 Bump `PARSER_VERSION` to 18. Verify `tests/test_footprint.py::test_upgrade_records_footprints` (the
  session-indexing delta's new scenario) and that the existing parser-version tests pass.

## 4. Config (commit 4, `feat:`)

- [ ] 4.1 Add `footprint_bytes_per_token` to `records/settings.py` and `config.py` (D7). Verify the spec's "Token
  estimate" scenarios, including `tests/test_config_records.py::test_bad_footprint_ratio_ignored`, and that a string,
  a negative number and `true` are each rejected with one warning.

## 5. `sessions footprint <session>` (commit 5, `feat:`)

- [ ] 5.1 Add `sql/footprint.sql` (`FootprintSQL`), `session_index/footprint.py` and their records, with a
  `tests/test_records.py` check per query (D8). Verify `tests/test_sql_loader.py` and `tests/test_records.py` pass.
- [ ] 5.2 Add `footprint_cli.py`, its arg record in `records/args.py` and its parser helper (D8, D9, D10). Verify the
  spec's "Footprint of one session" and "Transcripts without request shapes" and "Sessions with no footprint" scenarios in
  `tests/test_footprint_cli.py`, plus "The two forms of footprint", "Which turns and pieces are listed" and
  "Pieces count when added", the arg-record check, and that the command works in script mode. Update
  `tests/fixtures/cli_help/top.txt` and add `footprint.txt`, and check `tests/test_cli_help.py` passes.
- [ ] 5.3 Read-only: verify `tests/test_footprint_cli.py::test_old_schema_reads_as_empty`.

## 6. `sessions footprint --by` (commit 6, `feat:`)

- [ ] 6.1 Add the `--by` template and its whitelisted group map, the window and automated-session filters and
  `--agents` (D8, D11). Verify the spec's "Footprint across sessions", "Filters for footprint across sessions" and
  "Subagent footprints" scenarios, and
  `tests/test_sql_slots.py` with every slot filled by every fragment.

## 7. Docs (commit 7, `docs:`)

- [ ] 7.1 Update DOMAIN.md (the two tables, the kinds table, the estimate), README (§ The CLI and § Optional config
  file), CLAUDE.md (the new modules, the module count, and the table list, fourteen to sixteen), TECH-DEBT.md
  (search counts meta entries with `origin`, `hookText` or `sourceToolUseID` as prompts, design D6), the `session-index` skill (route "what filled my
  context" questions to `sessions footprint`), and mark A3 done in the roadmap. Verify by reading each against the
  spec, and that `tests/` doc-drift checks pass.

## 8. Acceptance

- [ ] 8.1 On a tmp copy of the live DB, with tmp paths for every `SESSION_INDEX_*` variable, run an index pass, then
  `sessions footprint` on the largest session (953 turns as of task 1.1) and on one pre-2.1.322 session. Verify: every turn's context
  size matches the transcript's usage (a script checks all turns), the top pieces are plausible, the old session
  shows the no-shapes note, and `sessions footprint --by mcp --week` and `--by reminder --agents` print. Paste the
  output in the PR.

## Workflow follow-up

- After merge, archive the change (`/opsx:archive`) in its own PR, syncing the `context-footprint` spec and the
  `session-indexing` delta into `openspec/specs/`.
