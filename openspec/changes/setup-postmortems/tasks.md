# Tasks

The work is test-first: write each test, watch it fail, then implement. `uv run pytest` and `just lint` must pass
on every commit. A size message whose count changed is regenerated in the same commit, with `--allow-growth` only
for that rewording; list each in the PR.

After each group:
- **Output check:** run `scripts/cli_compare.sh <previous commit>`. It must report IDENTICAL for every group. It
  runs only existing commands (an old ref has no `hooks` or `postmortem`), so the new commands are checked by their
  tests and by task 8.1. The comparison never re-parses, so group 3's event and friction invariants are checked by
  task 3.5 instead.
- **Script mode:** check it for the commands the group changes.
- **Review:** get a code-reviewer pass.
- **Commit:** make one commit.

Tests use tmp projects dirs, a tmp DB and a tmp `archive_dir` (A1's autouse fixture in `tests/conftest.py`). No test
touches the real DB, config, archive, plugins or projects dirs. Live checks run on a copy of the DB with every
`SESSION_INDEX_*` path set to tmp paths. Fixtures for hook and permission entries copy the field set and text of a
real entry, with the text shortened. If a function over the complexity threshold needs changes, or `parsing.py`
would grow, or `search.py`, `cli.py` or `indexer.py` would grow beyond registration, the work
stops and the question goes back to the user.

## 0. Refactor (commit 0, `refactor:`)

- [ ] 0.1 Move `parsing._normalize_for_match` and `_is_correction` to `text.py` as public functions, with `parsing.py`
  calling them (D4). Verify `tests/test_friction_signals.py` passes, the comparison reports IDENTICAL and
  `parsing.py` shrinks.

## 1. Survey and shapes (commit 1, `docs:`)

- [ ] 1.1 Re-run the survey over every live transcript in all environments, read-only (design § Context), and record
  in DOMAIN.md, with the date and file count: the hook attachment types with their fields and counts, the
  `hookName` forms, `stop_hook_summary`'s fields, the `permissionDecision` fields with the reject reason codes and
  sources, the PreToolUse block text with and without a command, and the denial phrases (D3). Note that the hook output
  field `permissionDecision` is a different thing from the transcript's. Check and record: how many Stop runs come
  only from summaries (D5), that every summary with `agentId` is in a subagent transcript, whether an async hook
  writes both a `hook_success` and an `async_hook_response` for one run (D5), whether any `hook_blocking_error` has an
  event other than `PreToolUse`, `Stop` or `SubagentStop`, and that every failed result the rules call a hit is one by
  reading 20 of them. Verify: the numbers are in DOMAIN.md; if a
  check fails, the spec and design are changed in this commit before any code.

## 2. The pure pass (commit 2, `feat:`)

- [ ] 2.1 Add `records/hooks.py` (`HookRun`, `HookOutcome`, `GuardrailHit`, `DenialSource`, `FollowedBy`) and
  `session_index/hook_shape.py::runs` (D5). Verify the spec's "Hook runs from attachments" and "Hook runs from Stop
  summaries" scenarios in `tests/test_hook_shape.py`, plus a numeric-string `exitCode`, an `async_hook_response` with
  no `toolUseID`, a timed-out `hook_cancelled`, and a summary in a subagent transcript named `SubagentStop`.
- [ ] 2.2 Add `failed_results`, and the hits of `guardrails` without what came next (D2, D3). Verify the spec's
  "Blocked and denied calls are guardrail hits" and "Denial sources" scenarios, a 600-character message cut to 500,
  that a result with a hook-error prefix and an `accept` decision is still a block, and that a Stop block recorded by
  both an attachment and its summary is one hit.
- [ ] 2.3 Add what came after a hit (D4). Verify the spec's "What came after a hit" scenarios, and that a curly
  apostrophe in the prompt still matches `that's`.
- [ ] 2.4 Check the parsing boundary: `hook_shape` imports only `records`, `text` and the stdlib, and every function
  in it is under the complexity threshold. Verify with
  `tests/test_hook_shape.py::test_hook_shape_imports_only_records_text_and_stdlib` and `just lint`.

## 3. Events and storage (commit 3, `feat:`)

- [ ] 3.1 Add `HOOK_BLOCK` and `DENIED` to `EventKind`, `hook_shape.relabel`, its call in `transcript_scan.scan`,
  and `parsing._extract_user_events` calling `hook_shape.failed_results` (D2). Verify the event-log-audit delta's
  scenarios in `tests/test_session_events.py` (through `scan`), the usage-signals delta's scenario in
  `tests/test_friction_signals.py`, the mismatch case (events left as they are, NULL `event_seq`, one warning, the
  session indexed), that `parsing.py` didn't grow, and that every existing event and friction test passes unchanged.
  `tests/test_records.py`'s exact `EventKind` list gains the two kinds; name it in the commit.
- [ ] 3.2 Add schema step 19 (`sql/migrations/0019_hook_activity.sql`, not deferred) and the two tables in
  `schema.sql` (D1). Verify `tests/test_schema_migrations.py`'s fresh-DB-equals-migrated-DB and step-order checks
  pass, with its `LATEST == 18` assertion changed to 19 and a step-19 test like the step-18 one.
- [ ] 3.3 Put `runs` and `guardrails` on `Snapshots` in `transcript_scan.scan`, and write both tables in
  `index_writers.write_snapshots`, with the delete and insert queries in `sql/indexer.sql` (D1, D2). Verify: a fixture
  session and its child have runs and hits under their own keys, each hit's `event_seq` is the seq of a `hook_block`
  or `denied` event, and a re-index replaces rather than duplicates them. Add the two tables to the table lists of
  `tests/test_index_rows_golden.py` (regenerating `index_rows_golden.json`), `tests/test_subagents_not_sessions.py`
  and the session-archive "rows in every table equal" test, and check each still passes.
- [ ] 3.4 Bump `PARSER_VERSION` to 19. Verify the session-indexing delta's scenario
  (`tests/test_hooks.py::test_upgrade_records_hooks`) and that the existing parser-version tests pass.
- [ ] 3.5 Friction and events on real transcripts: copy the live projects dirs to a tmp dir, and index the copy into
  two tmp DBs (every `SESSION_INDEX_*` path a tmp path), one from a worktree of the commit before group 3 and one from
  this commit. Verify with a script: every session's and child's interrupts, tool errors, AskUserQuestion calls and
  corrections are equal; the events are equal except `error` → `hook_block`/`denied` relabels, each of which has a
  guardrail row; and no mismatch warning was printed. Paste the summary in the PR.

## 4. `sessions hooks` (commit 4, `feat:`)

- [ ] 4.1 Add the two tables' per-row entries to `search_filters.OWNER_FILLS`, `sql/hooks.sql` (`HookSQL`) and its
  records, with a `tests/test_records.py` check per query and fill (D6). Verify `tests/test_sql_loader.py`,
  `tests/test_sql_slots.py` (every slot filled by every fragment and Filters condition) and `tests/test_records.py`
  pass.
- [ ] 4.2 Add `hooks_cli.py`, its arg record and parser helper, and its four registration lines (D6, D9). Verify the
  spec's "Hooks report" scenarios in `tests/test_hooks_cli.py`, plus `--agents`, `--week` and `--include-automated`,
  the arg-record check, `--name` with a `%` or `_` in it matching only literally, a hit named `hook:tool.check` listed
  with 0 runs, and that the command works in script mode. Update `tests/fixtures/cli_help/top.txt`, add `hooks.txt`,
  and check `tests/test_cli_help.py` passes.

## 5. `sessions postmortem` (commit 5, `feat:`)

- [ ] 5.1 Add `sql/postmortem.sql` (`PostmortemSQL`), `session_index/postmortem.py`, `records.Postmortem` and its
  parts, with a `tests/test_records.py` check per query (D7). The top 3 groups come from `footprint.top_groups` over
  all pieces. Move the MCP server expression to a shared constant if
  `footprint.py` doesn't already expose one, and check the comparison still reports IDENTICAL. Verify the spec's
  "Skills and MCP sections", "Hooks and guardrails sections", "Friction, footprint and compactions sections",
  "Subagents section" and "Sections say what wasn't recorded" scenarios in `tests/test_postmortem.py`.
- [ ] 5.2 Add `postmortem_cli.py`, its arg record and parser helper, and its four registration lines (D7, D9).
  Verify the spec's "Postmortem of one session" scenarios in `tests/test_postmortem_cli.py`, a child key being an
  error, the arg-record check, and that the command works in script mode. Update `top.txt`, add `postmortem.txt`,
  and check `tests/test_cli_help.py` passes.

## 6. `sessions skills --retired` (commit 6, `feat:`)

- [ ] 6.1 Write `session_index/builtin_commands.txt` (D8) from https://code.claude.com/docs/en/commands, with the Claude
  Code version in a comment: the documented built-in commands and bundled
  skills, plus each slash name in the live index with no file definition that the docs or a live session confirm
  is built in. Verify: list the live index's undefined names before and after, and every name the list removes is
  in the PR with where it was confirmed.
- [ ] 6.2 Add `sql/skill_inventory.sql` (`SkillInventorySQL`), `session_index/skill_inventory.py` and its records,
  and `--retired` in `cli_usage.cmd_skills` and the `skills` parser (D8). Verify the skill-inventory spec's scenarios
  in `tests/test_skill_inventory.py` (tmp config dirs, plugin lists and project dirs only), `--agents`, that
  `builtin_commands.txt` is found in script mode, and that `tests/test_cli_help.py` passes with `skills.txt`
  updated.

## 7. Docs (commit 7, `docs:`)

- [ ] 7.1 Update DOMAIN.md (the two tables, the two event kinds and the hook-run outcomes), README (§ The CLI),
  CLAUDE.md (the new modules, the module count, the table list from sixteen to eighteen, and the subcommand list),
  the `session-index` skill (D10), and mark A4 done in the roadmap. Verify by reading each against the specs, and
  that `tests/` doc-drift checks pass.

## 8. Acceptance

- [ ] 8.1 On a tmp copy of the live DB, with tmp paths for every `SESSION_INDEX_*` variable, run an index pass, then
  `sessions hooks`, `sessions hooks --name PreToolUse`, `sessions skills --retired`, and `sessions postmortem` on a
  session with hook blocks and on one pre-2.1.322 session. Verify with a script: the counts of hook runs per outcome
  and of hits per kind and source equal the survey's (task 1.1) for the indexed files. (Friction is checked by task
  3.5; the live DB copy is at an older parser version, so comparing against it would show differences this change
  didn't cause.) Paste the output in the PR.
- [ ] 8.2 The roadmap's acceptance: the user names one team session they call a success and one they call a
  failure. Run `postmortem` on both, answer the UC6 example questions from its output, and ask the user whether
  they agree with the evidence. Record the sessions and the answer in the PR.

## Workflow follow-up

- After merge, archive the change (`/opsx:archive`) in its own PR, syncing the three new specs and the
  `event-log-audit`, `usage-signals` and `session-indexing` deltas into `openspec/specs/`.
