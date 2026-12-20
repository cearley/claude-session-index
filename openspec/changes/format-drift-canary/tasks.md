# Tasks

The work is test-first: write each test, watch it fail, then implement. `uv run pytest` and `just lint` must pass
on every commit. A size message whose count changed is regenerated in the same commit, with `--allow-growth` only
for that rewording; list each in the PR.

After each group:
- run `scripts/cli_compare.sh <previous commit>`. It must report IDENTICAL until group 4 adds `doctor format`.
  After that, its own lines differ from any ref before group 4, where `doctor` is a bare-text search, so those two
  lines are read past and every other command must be IDENTICAL;
- check script mode for the commands the group changes;
- re-measure D9's line ledger: `parsing.py`, `indexer.py` and `cli.py` end no longer than today (572, 814, 865),
  `topic_capture.py` stays under 500, and `scan_transcript` is unchanged. A file that would end longer stops the
  work, and the question goes back to the user;
- get a code-reviewer pass;
- make one commit.

Tests use tmp projects dirs, a tmp DB and a tmp `archive_dir` (A1's autouse fixture in `tests/conftest.py`). No test
touches the real DB, config, archive or projects dirs. Under A1's D9 rule, if any function over the complexity
threshold other than `_parse_session` needs changes, the work stops and the question goes back to the user.

## 0. `_parse_session` returns a record; the writers and hook imports move (commit 0, `refactor:`)

- [x] 0.1 Confirm the existing indexing tests cover every key of `_parse_session`'s dict. Where one isn't checked
  through the DB, add a characterization test, and verify it passes on the unchanged code.
- [x] 0.2 Add the frozen `ParsedSession` and `SummaryTopic` records (`records/transcript.py`, D9). `_parse_session`
  returns `ParsedSession`, and `_reparse` uses `dataclasses.replace`. Switch the six test modules D9 lists from
  dict keys to attributes. Verify:
  - `_parse_session`'s complexity doesn't rise;
  - the writers' `cast` entries leave `lint-baseline.json` (rewritten with `--allow-growth` only for the two
    size-message rewordings, D9);
  - the comparison reports IDENTICAL.
- [x] 0.3 Move the snapshot writers (tools, agents, skills, models, content, files, activity, events) into `session_index/index_writers.py` as functions of `(conn, parsed)`,
  with the script-mode import pattern. `_upsert_session` calls them. Verify that `indexer.py` is about 40 lines
  shorter, the indexing tests pass unchanged, and the comparison reports IDENTICAL.
- [x] 0.4 Replace `topic_capture.py`'s lazy imports in `trigger_full_index` and `start_archive_copy` with one
  `_sibling(name)` helper (package import, else the script-mode sibling). Verify that the hook tests pass
  unchanged, that a hook run in script mode still re-indexes and starts the copy, and that the file shrinks.
- [x] 0.5 Update `docs/TECH-DEBT.md`: `_parse_session`'s row says its dict is now a record (A5 group 0), with the
  new score. Update CLAUDE.md's architecture list with `index_writers.py`.

## 1. Table printers move out of `cli.py` (commit 1, `refactor:`)

- [x] 1.1 Move `_print_cost_table` and `_print_memory_report` (with `_print_friction_table` and `_format_cost`, the
  rest of the table rendering; `analyzer.py` now imports `format_cost` from there) into `session_index/cli_tables.py`, bodies unchanged
  and names made public, with the script-mode import pattern. `cli.py` imports them. Point any test that imports
  them from `cli` at the new module. Verify that `cli.py` shrinks by about 60 lines, the cost and memory-report
  tests pass, and the comparison reports IDENTICAL.
- [x] 1.2 Update CLAUDE.md's architecture list with `cli_tables.py`.

## 2. The observing pass and the known list (commit 2, `feat:`)

- [x] 2.1 Write `tests/test_format_shape.py` and watch it fail. It covers the format-canary scenarios "Subtypes,
  blocks, message and usage keys", "Malformed entries", "Oversized values" and "Entry without a version", plus:
  - an entry with `version: ""` or a non-string version takes the fallback, and no sighting has `""` as its
    version;
  - `observe` returns the same sightings for the same entries on every call (no shared state);
  - `format_shape.py` imports only `records` and the stdlib (an import scan, like the parsing boundary's).
- [x] 2.2 Add `records/format.py` (`FormatKind`, `FormatSighting`) and `session_index/format_shape.py` (D1, D2).
  Verify that the tests pass, every new function is under complexipy's threshold, and strict pyright is clean.
- [x] 2.3 Generate `session_index/format_known.txt` once (D4), by running `format_shape.observe` over a read-only
  walk of the live transcripts from a throwaway script outside the repo. Add the file to `pyproject.toml`'s
  package data. Write and pass `test_known_list_is_sorted_unique_and_typed` and
  `test_fixture_values_are_all_known`, putting synthetic-fixture-only values in a test-side allowlist, never in
  the shipped file. (`custom-title` and the legacy `summary` type, which the parser reads but the live sample
  lacks, are listed by hand with the fields the parser reads.) Check that a built wheel (`uv build`, then list the wheel) contains the file.
- [x] 2.4 Update `docs/DOMAIN.md` invariant 4: `format_shape.py` joins `parsing.py` as the parsing boundary.

## 3. Recording observations during parses (commit 3, `feat:`)

- [x] 3.1 Write these tests (in `tests/test_format_canary.py`) and watch them fail:
  - "Unknown entry type and unknown field", using a new drift fixture `tests/fixtures/format_drift.jsonl`: an
    unknown entry type with two fields of its own, and an `assistant` entry with one unknown top-level field,
    all at version `9.9.9`;
  - "Empty version string", "Re-parse doesn't duplicate", "Later session becomes the sample", "Sighting without
    a time", and "Deleted transcript and pruned copy";
  - "Rebuild from a copy", and "Upgrade to version 16 observes existing sessions" (a DB stamped 15, with one
    session on disk and one archive-only);
  - "Failed write records nothing", "Failed observation write keeps the session", and "Other tables unchanged"
    (observing switched off by patching `observe` to return `()`);
  - the schema tests: step 16 upgrades every `tests/fixtures/pre_a0_schemas/` DB to the same tables and indexes
    as a fresh install, and a read command on a step-15 DB doesn't migrate it.
- [x] 3.2 Add schema step 16 (`sql/migrations/0016_format_observations.sql`, `schema.STEPS`, `schema.sql`, D3),
  `sql/format.sql` (`FormatSQL`, with D3's widening UPDATE) with its record mappings in `tests/test_records.py`,
  and `format_canary.record` inside a savepoint (D8), called from `index_writers`. Call `observe` in
  `_parse_session`. Bump `PARSER_VERSION` to 16 with a comment. Verify that the tests pass,
  `tests/test_sql_loader.py` runs `EXPLAIN` on every new query, and the ledger holds.
- [x] 3.3 Update `docs/DOMAIN.md`: a Format observation and Format review entity section, invariant 3's fifth
  lifecycle (accumulating), Schema versioning's step list, and Relationships.
- [x] 3.4 On two tmp copies of the live DB (`SESSION_INDEX_DB`, with a tmp `archive_dir`), run one incremental
  pass on the second only. Record its time, against a pass at parser version 15, and the row count of
  `format_observations`. Then run `scripts/cli_compare.sh`'s command list with this commit's code against both
  copies and diff the outputs. They must match, apart from output that shows index times. That checks "no output
  change" on really re-parsed data. Delete the copies afterwards.
  Done as a stricter variant: the first copy got a forced full re-parse with group 2's code (parser 15), the second
  this commit's incremental pass, so both hold freshly re-parsed rows and transcripts that grew since the live
  index don't show as diffs. 537 transcripts: 29.6 s at parser 15, 32.0 s at 16 (+8%); 8,047 observation rows from
  173 sample sessions; the command list's 74 outputs IDENTICAL between the copies.

## 4. `sessions doctor format` and `--ack` (commit 4, `feat:`)

- [x] 4.1 Write the tests for the requirements "`sessions doctor format` lists unreviewed values", "The report
  states its coverage and its empty case", "`--ack` marks values reviewed" and "Acknowledgements hold across
  versions and fail safely" (every scenario), through `cli.main`, plus a `DoctorFormatArgs` check in
  `tests/test_cli_arg_records.py`. Watch them fail.
- [x] 4.2 Run the comparison first. Then implement:
  - `"doctor"` in `cli.SUBCOMMANDS`;
  - the `doctor` subparser in `cli_args.py`, and `DoctorFormatArgs`;
  - `_cmd_doctor_format` in `cli.py`;
  - the report and ack logic in `format_canary.py` (D5), with report records in `records/format.py`.

  Add `doctor format` and `doctor format --all` to `scripts/cli_compare.sh` (against a ref from before this
  group those two outputs always differ: there `doctor format` is a search). Verify:
  - the tests pass, and the ledger holds;
  - the listing opens the DB read-only, and `--ack` never migrates it;
  - the comparison reports IDENTICAL for the existing commands.
- [x] 4.3 Update README (§ The CLI: `doctor format`, `--all`, `--ack`, and that a bare search starting with
  "doctor" needs `sessions search`), `skills/session-index/SKILL.md` (route "has Claude Code's format changed" to
  `doctor format`), and CLAUDE.md (the subcommand list, and `format_canary.py`/`format_shape.py` in the
  architecture).

## 5. The SessionEnd notice (dropped, D6)

- [x] 5.1–5.3 Built and tested (the notice, its silence on every failure, a 100 ms busy timeout, the README
  lines), reviewed, then removed with its commit before push when task 6.2 showed Claude Code never displays it.
  Step 16 lost its `notified_at` column (`refactor:` commit); the roadmap acceptance test was re-sourced without
  the notice (`test:` commit). `topic_capture.py` ends at 492 lines.

## 6. Live check and wrap-up (commit 6, `docs:`)

- [x] 6.1 On a tmp copy of the live DB, after a pass with this branch: run `sessions doctor format` and `--all`.
  Expect no drift, or only values from versions newer than the seed, and record what it shows. Then `--ack` one
  value on the copy and confirm it's gone from the listing. Delete the copy afterwards.
  - Results (2026-12-19): a copy of the live DB (schema 15) and an APFS clone of the archive; the branch's pass
    took 34.6 s and re-parsed 537 sessions with 0 errors. `doctor format` and `--all` both showed no drift, every
    observed value known, "Observed 537 of 1,838 indexed sessions" with the rest note. With nothing real to
    acknowledge, one synthetic row (`field user.a5LiveCheck`, 2.1.999) was added to the copy: it was listed,
    group 5's `announce` (since removed, D6) printed one line for it and then nothing, `--ack user.a5LiveCheck` acknowledged it (exit
    0), the listing was then clean, and `--all` showed it with its ACKED date. The copy was deleted.
- [x] 6.2 Live check of the notice, in a throwaway Claude Code session with this branch's hook installed and
  `SESSION_INDEX_DB` pointing at a tmp copy that holds one unannounced value: end it once with `/exit` and once
  with `/clear`, and record whether the `systemMessage` line is visible each time. If it isn't visible on either,
  switch to one plain stderr line (D6's fallback) and repeat. If neither channel shows, stop and ask the user
  (D6). Record the result in DOMAIN.md.
  - Results (2026-12-20, Claude Code 2.1.353, Herdr Desktop): on `/exit` and on `/clear` the hook re-indexed the
    session and stamped the value, but no line was shown. The hooks docs say SessionEnd's JSON output, such as
    `systemMessage`, is discarded, and stderr is shown only on exit 2, so the stderr fallback wasn't tried. A
    `terminalSequence` line was tried instead: the debug log shows it parsed, then rejected by the allowlist
    (OSC 0/1/2/9/99/777 and BEL only). `printf` tests of OSC 9 and OSC 777 showed no notification in Herdr.
    The user chose to drop the notice (D6). DOMAIN.md records it under **Format review**.
- [x] 6.3 Update the roadmap (A5 done) and CLAUDE.md's test counts, and verify that
  `openspec validate format-drift-canary --strict` passes.
  - Results: the roadmap marks A5 done without the hook notice; CLAUDE.md says 55 test modules, 1163 tests; the
    proposal, design D6, the format-canary spec's acceptance scenario, README and SKILL.md drop the notice (the
    topic-capture delta is gone); validation passes.

## Workflow follow-up

- Ask before pushing, then open one PR (`--repo cearley/claude-session-index`). Leave release PR #3 open.
- After the PR merges, archive this change and check that `openspec/specs/format-canary/spec.md` exists.
