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
- **Checks:** 1163 tests pass. The comparison against `old-history` is IDENTICAL (76 outputs; `plain/67` exits
  nonzero on both sides). Script mode works for `index`, `stats`, `tools`, `skills`, `files --session`, `cost`,
  `friction`, `recent`, `find`, `context` and `analytics`.

## 1. Shapes and the pure pass (commit 1, `feat:`)

- [x] 1.1 Record the subagent file shapes in DOMAIN.md, from the survey in design.md Context:
  - location, metadata keys, id forms and the harness prefixes;
  - entry fields;
  - the parent's `Agent` call and result;
  - teams.

  Add a **Subagent** entity section for `session_subagents`, and the owner-key rule for the per-session tables'
  `session_id` column, with foreign keys staying off. Record the 115 orphan folders and why they aren't indexed.
  Extend invariant 3 with the new table.
- [x] 1.2 Add test fixtures under `tests/fixtures/subagents/`: one session with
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
- [x] 1.3 Add `records/subagent.py`: `AgentEnd` (`TextEnum`), `AgentCall`, `AgentMeta`, `ParsedChild`,
  `AgentRef`, and the `sessions agents` row record.
- [x] 1.4 Add `session_index/subagent_shape.py` (D2): `agent_calls`, `child_prompt` and `how_it_ended`, pure.
  Write tests for "How a child links to its parent", "How a child ended" and "Prompt cut".

Group 1 results:
- **Deviation (the ending rule):** a parent's tool result counts as `finished` only when it reports the work.
  363 of 522 `Agent` results are `async_launched` and 35 `teammate_spawned`, and a background skill fork answers
  `background: true`; those only say the agent started. Their metadata records `finished`. The spec gains the
  "A launch is not an ending" scenario, and design D2 says so.
- **Deviation (the pass's shape):** `agent_calls` returns every call in order (`AgentCall.agent_id` is None when the
  result names none, as an error result doesn't), and `find_call` applies the precedence (agent id, then
  `meta.toolUseId`). `meta_from` (the metadata's typed fields) and `described` (type and description, each from
  the metadata, else the call) are pure too, so `subagent_index` only reads the file.
- **`text.clean_user_text`** now takes `dict[str, object]` (pyright strict at the new call site); the baseline
  went from 455 recorded pyright findings to 452.
- **Lines:** `subagent_shape.py` 159, `records/subagent.py` 102; the ledger's modules are unchanged.
- **For group 2 (review Q2):** every nested child's starting call (45 of 45) is in its parent agent's transcript,
  so `index_children` runs `agent_calls` over each child's entries too and looks a nested child up in its
  `parentAgentId`'s calls. No agent id is named by two results (Q3), and forked-skill prompts are plain text (Q1).
- **Review:** COMMENT. Fixed: the spec's pure-pass Sources point at `tests/test_subagent_shape.py`; DOMAIN.md names
  the owner-key tables; survey counts reworded; a teammate's prompt loses its message tag; a result that shares
  its entry with another isn't credited as completed; `ParsedChild.parser_version`; a fixture README.
- **Checks:** 1196 tests pass; the comparison against `old-history` is IDENTICAL; `subagent_shape` imports in script
  mode.

## 2. Indexing children (commit 2, `feat:`)

- [x] 2.1 Add schema step 17 (`0017_session_subagents.sql`, `schema.sql`, `schema.STEPS`), `sql/subagent.sql`
  (`SubagentSQL`), and the records checks in `tests/test_records.py`. The migration tests cover step 17 on a
  step-16 DB.
- [x] 2.2 Add `session_index/subagent_index.py` (D2, D4): `child_files`, the metadata read, the due check, and
  `index_children`, which parses each due child before the session's upsert and writes its row and snapshots
  inside the upsert's `try`, before the commit (D4). It takes the recorded transcript path. Call it from
  `_index_file`, `index_session` and `_reparse`, and carry child errors in `IndexOutcome`. Add the test that
  `connect()` leaves foreign keys off. Write tests for "Which subagent transcripts are
  indexed", "Nested agents and teams", "What a child row records", "Children follow their session's re-parse"
  (except the archive scenario) and the hook scenario, in module and script mode.
- [x] 2.3 Archive rebuild of children (D5): `transcripts.readable(..., child=True)` and the session's archived
  child files from `ArchiveSQL.session_files`. Write the "Child rebuilt from the archive" test, and one that
  every other `readable` caller still refuses a sidecar row.
- [x] 2.4 Add the D7 session-only condition to every query listed in 0.4, `search_content` included (also under
  `--include-automated`). Write the "Children are not sessions" test: index the fixture set with and without its
  child files, and compare every `cli_compare` command except search, `doctor format` and `archive status`/`verify`
  (D7). Search, at this point, must also print the same with and without the child files. Also write the activity-reporting "Child time not counted" test.
- [x] 2.5 Format canary: a child's parse calls `format_canary.record` with its key as the sample. Add the values
  today's subagent transcripts hold to `format_known.txt`, and print a child sample as D10 says. They are found by a read-only `format_shape.observe`
  run over the files, with the list reviewed in the PR. Write the "Child values recorded" test.
- [x] 2.6 Bump `PARSER_VERSION` to 17, with the "Upgrade to version 17" test. On a tmp copy of the live DB (every
  `SESSION_INDEX_*` variable set to tmp paths except the projects dirs, which are read-only), time one pass and
  record the child count.

Group 2 results:
- **Deviation (errors):** child read errors go through `SessionIndexer.child_errors`, reset per pass and added to
  its `errors`, not through `IndexOutcome` (an enum of one file's outcome).
- **Deviation (inputs):** `parse_children(conn, ChildSource, transcript, source_env, parent_calls)` takes the
  session id from the recorded transcript's stem; `write_children` runs inside `_upsert_session`'s `try`.
  `ParsedSession.agent_calls` carries the session's calls (records/subagent.py imports `Snapshots` only for type
  checking, since transcript.py imports `AgentCall`).
- **Deviation (D5):** `readable(..., child=True)` also accepts a child's `.meta.json` copy, so a child rebuilt
  from the archive keeps its type and ending.
- **Due check:** only child files on disk are compared (size, mtime, parser version), so a gone child whose row
  is stale never makes its session due every pass.
- **Search under `--include-automated`:** the session-only condition is in `search_content`, but the comparison
  can't see it: before group 4, search's own session lookup drops a child's match anyway.
- **Known list:** 27 values from the 612 subagent transcripts that have a session (`agentId` and `toolLimits`
  fields, `fork-context-ref` and its fields, `attachment/team_context`, `user.brief`, `user.toolEndsTurn`, ...),
  found by a read-only `format_shape.observe` run; listed in the PR.
- **Review:** COMMENT. Fixed: a fixture child now uses a skill and an agent type no session uses, and a test checks
  every per-session table has child rows (mutation-checked: dropping `count_agents`' condition fails `stats`); a
  rollback test for D4; a same-id session in two projects dirs no longer makes both copies due every pass
  (`children_due` skips a row whose recorded path is another existing copy); docstring, set membership, a tuple
  for `ChildSource.correction_patterns`. Left as is: an unreadable child that has an old row and has changed is
  retried each pass (one error per pass until it can be read); a child that changes while its session's
  transcript is gone waits for the next forced or version re-parse; `CHILD_HINT` names `sessions agents`, which
  group 3 adds in the same PR.
- **Timed pass** (tmp copies of the live DB and archive, real projects dirs read-only): 543 sessions re-parsed and
  612 children indexed in 47.9 s, 0 errors (521 finished, 90 not observed, 1 stopped); a second pass took 1.2 s.
- **Lines:** `indexer.py` 641, `parsing.py` 571, `search.py` 541, `subagent_index.py` 263, `transcripts.py` 167.
- **Checks:** 1305 tests pass; the comparison against `old-history` is IDENTICAL; script mode works for `index`,
  `index --session`, `stats`, `tools`, `skills`, `files --session`, `doctor format`, `search` and `recent`.

## 3. `sessions agents` (commit 3, `feat:`)

- [x] 3.1 Add `SubagentSQL.children_of`, its record and `tests/test_records.py` coverage.
- [x] 3.2 Add `session_index/agents_cli.py` (D9), which checks that the resolved id is a `sessions` row, the `agents` subparser in `cli_args.py`, its args record, and
  registration in `cli.HANDLERS`. Write the tests for "The agents tree" and its empty and unknown cases, in module
  and script mode.

Group 3 results:
- **Query:** `children_of` reads `active_minutes` through `COALESCE(..., 0)` (the column is nullable) and sorts
  children with no start time (unreadable) last.
- **Output:** tokens print whole under 1,000, then `41.2k`, then `1.3M`; minutes as `3m`. A line with no
  description falls back to the prompt, uncut (at most 300 characters, as stored).
- **Errors:** an unknown prefix, an unknown full id and a child key all print `No indexed session matches '<id>'.`
  on stderr and exit 1; an ambiguous prefix keeps `cli.main`'s `AmbiguousSessionId` message.
- **Review fixes (COMMENT):** a child in a parent cycle or naming itself as parent prints at the top level
  instead of being dropped; the task text is joined onto one line; an `ended` value this version doesn't know
  prints as stored; `999,950` tokens print as `1.0M`, not `1000.0k`. New tests on hand-built rows cover deep
  nesting, sibling order, cycles and the token cut-offs, and a fixture test ties two start times against rowid
  order and sorts a NULL start last (both ORDER BY mutations now fail a test).
- **Left as is:** children of an orphan folder have no session row, so `sessions agents` can't list them (they
  aren't indexed, D1).
- **Tests:** `tests/test_cli_agents.py` (18), plus the `agents` entries in `test_cli_arg_records.py` (its handler
  scan now reads `agents_cli.py`), `test_cli_help.py` (new `agents.txt`, `top.txt` regenerated) and
  `test_records.py`. 1329 tests pass.
- **Checks:** `just lint` no new findings (baseline rewritten with `--allow-growth` only for `build_parser`'s
  statement count, 120→123, and `cli.py`'s size, 694→698); `cli_compare.sh old-history` IDENTICAL (76 outputs);
  script mode on the fixture and on the tmp live copy (a session with 20 children three levels deep);
  `openspec validate --strict` valid.
- **Lines:** cli 698 (≤814), agents_cli 90; the rest unchanged.

## 4. Search (commit 4, `feat:`)

- [x] 4.1 Change `search_content` and `SessionSearch.search` (D8): the owner mapping, one match per owner in SQL
  (`ROW_NUMBER`), the automated filter through the owner, `--mine`, and `SearchHit.agent`. The Python dedupe and
  overfetch go. Write the session-search
  delta's tests.
- [x] 4.2 Add the hit card's agent line in `format_result` and `--context` through the child key. Verify that
  `analyzer.py` and `cli.py` don't grow.

Group 4 results:
- **Queries:** `search_content` is a CTE: the matches, their owner through `session_subagents` (LEFT JOIN), one
  row per owner by `ROW_NUMBER() OVER (PARTITION BY owner ORDER BY rank, rowid)`, the automated filter through
  the owner's `sessions` row, then `LIMIT`. `search_snippets` runs the same `MATCH` over the kept rowids (one
  `json_each` param). `ContentMatch` now holds `content_rowid`, `owner_id`, `role` and the child's `agent_id`,
  `agent_type` and description; new `ContentSnippet`. The overfetch and the Python dedupe are gone.
- **Deviation (older DBs):** read paths never migrate, so a DB short of step 17 has no `session_subagents`, and
  the join failed (`no such table`; `cli_compare.sh` caught it on the v16 snapshot). `{children}` is a template
  slot, `session_subagents` or an empty stand-in, chosen by `SubagentSQL.has_subagent_table`, whitelisted in
  `test_sql_slots.py` as `_SEARCH_CHILDREN`. `sessions agents` (group 3) had the same gap and now prints "No
  subagents indexed" there.
- **Deviation (`--context`):** `get_context(..., child=<agent id>)` takes the id, not the `AgentRef`, so its
  signature stays on two lines. `transcripts.context_session(..., child=)` swaps in the child's `file_path`
  (`SubagentSQL.child_file`), and `readable(..., child=True)` reads its archive copy.
- **Deviation (card):** the agent line is indented four spaces like the card's other lines,
  `    ↳ in subagent <type or ?> <agent-id>[: <description>]`, under the snippet.
- **Review fixes (APPROVE):** `--mine` leaves children out with `--claude` too (the spec's wording; role
  restriction still dropped); a child's prompt match is tagged `(prompt)` on the card, since Claude wrote it; the
  agent line's description is joined onto one line and cut to 80. New tests: which match wins inside a session,
  both ways round (the window's `ORDER BY ... DESC` mutation now fails), and orphan content ranking best doesn't
  take places in the limit (the `LEFT JOIN sessions` mutation now fails).
- **Left as is:** ties of exactly equal bm25 now break by rowid rather than FTS5's internal order; `get_context`
  with an unknown `child` says "Session not found" (only search passes `child`, with an id it just read).
- **Tests:** `tests/test_search_subagents.py` (13). `test_subagents_not_sessions.py` compares search only on
  terms no child holds (its EXTRA lines `search entry ...`). 1346 tests pass.
- **Checks:** `just lint` no new findings (baseline: three size messages, 7 old findings gone);
  `cli_compare.sh old-history` IDENTICAL (76 outputs) on the v16 snapshot; on the tmp live copy, `webhook` 8 ms,
  `the` 208 ms (task 6.1 compares against the old search).
- **Lines:** analyzer 586 (was 587), cli 698 (unchanged), search 559 (≤734), transcripts 176.

## 5. `--agents` (commit 5, `feat:`)

- [x] 5.1 Add the `{owner}` slot and its whitelisted fragments (D7's table, one fill per query). Fill it in `cost`,
  `friction`, `tools`, `skills`, `files` and `find --file`, and add every new fill to `tests/test_sql_slots.py` and
  `tests/test_records.py`.
- [x] 5.2 Add the `--agents` flag to those subparsers and their args records (`tests/test_cli_arg_records.py`).
  Write the tests for usage-signals, files-touched and "Tool and skill totals with --agents".

Group 5 results:
- **Queries:** `sessions_using_tool`, `top_tools`, `sessions_using_skill`, `top_skills`, `files_in_session`,
  `sessions_touching_path`, `cost` and `cost_per_model` read `{owner}`: the table ("own", so the default SQL is
  today's), or its rows summed per owner (`COALESCE(sub.session_id, t.session_id)` through a LEFT JOIN on
  `session_subagents`). File rows group by owner, path and op: counts summed, `MIN(first_ts)`, `MAX(last_ts)`,
  `MIN(rel_path)`. `cost` and `cost_per_model` take the same fill, so prices cover the rows shown. The fills are
  the `_OWNER` whitelist map in `search.py` (friction's in `_SIGNALS`, both added to `test_sql_slots.py`; the
  choice is typed `search.Owner`, `Literal["own", "agents"]`); the six plain queries became
  Templates, so `test_records.py` and the EXPLAIN test cover both fills, and `cost`'s choices are `<by>|<owner>`.
- **Deviation (friction):** its slot is `{signals}`, the three signal columns, since its counts are `sessions`
  columns: with `--agents`, `s.<count> > 0 OR EXISTS` a child of that session with the count above 0.
  `corrected` stays the session's (children have no correction count; their prompts are Claude's).
- **Deviation (`find --file`):** a new Filters condition, `file_agents`, whose subquery returns owners.
- **Deviation (API):** `--agents` is a mode of the searcher, `SessionSearch(db_path, agents=True)`, not a
  keyword on each method: the methods keep their signatures (no new PLR0913/PLR0917 findings on `find` and
  `sessions_touching_path`), and `cli.py` doesn't grow. `SessionSearch._owner()` picks the fill; a DB short of
  step 17 always reads "own", so `--agents` there prints what the default does.
- **Orphans:** a child key with no `session_subagents` row keeps its key as owner, so the `sessions` join or
  filter drops it, as by default.
- **Tests:** `tests/test_cli_agents.py` gains 13, on a synthetic session and child built in the test (`pair`:
  the session reads once with 100 output tokens; its child reads three times, one failing, and edits
  `src/app.py`, 50 tokens) and on the fixture set (`child-only-skill`; the two children's `parsing.py` reads
  merging). The spec scenarios, plus periods and the automated flag decided by the session, orphan rows,
  friction counting only a session's own children, and the pre-step-17 DB. Mutations checked: each SUM, MIN and
  MAX in the fills, the friction column, and the `EXISTS` correlation each fail a test. `--agents` added to the
  FULL lines in `test_cli_arg_records.py`; help fixtures regenerated. 1359 tests pass.
- **Checks:** `just lint` no new findings (baseline: two size messages); `cli_compare.sh old-history` IDENTICAL
  (76 outputs) on the v16 snapshot; script mode on the tmp live copy (612 children): every command with and
  without `--agents` 100–175 ms; `tools --agents` raises Edit from 9,458 to 10,672 uses, still 761 sessions.
- **Review fixes (COMMENT, no defects):** two mutations the reviewer ran survived and now fail a test: `find
  --file --agents` dropping the session's own touches (the `COALESCE` in `file_agents`), and friction's
  `--agents` fill dropping the session's own signals. `_SIGNALS` split out of `_OWNER`; the owner choice typed.
- **Left as is:** `files --session --agents` sums all of `session_files` before filtering (no index on the
  owner); about 100 ms on the live copy, noted in `docs/TECH-DEBT.md`. `find --agents` affects only `--file`
  (the spec's scope; `--tool`/`--skill` stay sessions' own); 6.2's README text says so.
- **Lines:** search 655 (≤734), cli 698 (unchanged), analyzer 586 (unchanged), cli_usage 142, cli_args 274,
  search_filters 212.

## 6. Live check and wrap-up (commit 6, `docs:`)

- [x] 6.1 On a tmp copy of the live DB and archive (every `SESSION_INDEX_*` variable set, `env -u
  CLAUDE_CONFIG_DIR`, projects dirs read-only), run a pass. Then:
  - check the roadmap's acceptance: pick one real multi-agent session, and check that `sessions agents <id>` lists
    every non-harness file in its `subagents/` folder with plausible counts;
  - search for a term found only in one of its subagent transcripts, and check that it returns that session with
    the agent line;
  - time a search for a common term against the same search before the pass (D8);
  - check that `sessions activity` and `sessions stats` match the copy from before the pass, apart from the
    re-parse.

  Record the numbers in this file.

Group 6.1 results (2026-12-20; fresh copies of the live DB, user_version 16 with 1,844 sessions, and its archive: one
kept read-only as "before", one passed with this branch; real projects dirs read-only; old code run as
`cli_compare.sh` does, `PYTHONPATH=<worktree of old-history^> python -P -m session_index.cli`):
- **Pass:** 543 sessions re-parsed and 616 children indexed (129 sessions) in 41.0 s, 0 errors; a second pass
  0.9 s. Endings: 525 finished, 90 not observed, 1 stopped.
- **Acceptance:** across all 246 sessions with a `subagents/` folder (117 hold only harness agents), every one of
  the 616 non-harness `agent-*.jsonl` files is a `session_subagents` row, and every row's file exists.
  `sessions agents 886c8450` lists its 30 children, one per file (code-reviewer, critic and executor runs, 12–89
  tools, 1–32 minutes, all finished).
- **Child-only term:** `overreach` occurs in one content row, child `a552dc1fd3fca6cc7` of `886c8450`. The new
  search returns that session with `↳ in subagent oh-my-claudecode:code-reviewer a552dc1fd3fca6cc7: Review A0b
  group 4 docs` and the match tagged `(prompt)`; `--context` prints the child's exchange. The old code finds
  nothing.
- **Search timing** (three runs each, ms; before = old code on the before copy, after = this branch after the
  pass): `the` 290/245/242 → 216/168/154, `test` 188/173/161 → 108/111/113, `webhook` 130/120/120 →
  101/107/106. Each returns 20 cards before and after; after, `test` has 17 agent lines and `webhook` 7.
- **stats and activity:** the same apart from (a) this live session, which grew between the copy and the pass
  (today 03:24 → 03:28, Bash +12, ToolSearch +1, one topic), (b) one re-parse: `edc11c22`'s row was from a parser
  that stamped no version, and the version-17 pass picked up its `superpowers:code-reviewer` call (Agents 19 →
  20 distinct), and (c) the order of the titles `activity` lists per day (`GROUP_CONCAT` follows row order, which
  the re-parse changed); every day's and project's minutes and session counts match.
- [x] 6.2 Update the docs:
  - README: `sessions agents` (and `sessions search agents` for the bare word), `--agents` (on `find`, only
    `--file` follows it), and search covering
    subagents, plus the downgrade note;
  - `skills/session-index/SKILL.md`: when to offer `sessions agents`;
  - CLAUDE.md: modules, table count and test count;
  - the roadmap: A2 done, with its PR.
- [x] 6.3 Run `openspec validate subagent-transcripts --strict`, the full suite, `just lint` and a final
  comparison against the commit before group 0.

Group 6 results:
- **Docs:** README gains a Subagents section (what is indexed, `sessions agents` with sample output, search's
  agent line, children not being sessions, `--agents` and its scope on `find`, the first pass, and going back to
  an older release), `--agents` lines in the CLI list, and `session_subagents` in the schema sketch. SKILL.md:
  search covering subagents, when to offer `sessions agents` and `--agents`, the owner key in Raw SQL, and the
  table. The roadmap marks A2 done (#34) and answers its time-accounting question. CLAUDE.md's counts were
  already current (28 modules, fourteen tables, 1359 tests).
- **Checks:** `openspec validate subagent-transcripts --strict` valid; 1359 tests pass; `just lint` no new
  findings; `cli_compare.sh old-history^` (the commit before group 0) IDENTICAL, 76 outputs, on the v16 snapshot.
- **Cleanup:** the tmp copies of the live DB and archive and the old-code worktree are deleted.
