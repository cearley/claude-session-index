# Tasks

The work is test-first: write each test, watch it fail, then implement. `uv run pytest` and `just lint` must pass
on every commit. A size message whose count changed is regenerated in the same commit, with `--allow-growth` only
for that rewording; list each in the PR.

After each group:
- run `scripts/cli_compare.sh <previous commit>`. It must report IDENTICAL until group 4 adds `archive`, and after
  that IDENTICAL for every other command;
- check script mode for the commands the group changes;
- get a code-reviewer pass;
- make one commit.

Tests use tmp projects dirs, a tmp DB and a tmp `archive_dir`:
- an autouse fixture in `tests/conftest.py` sets `SESSION_INDEX_ARCHIVE`, `SESSION_INDEX_DB` and
  `SESSION_INDEX_PROJECTS` to tmp paths for every test (added in group 2);
- `SessionIndexer` takes `archive_dir`, and `archive_spawn.spawn_copy` passes `--db`, `--archive-dir` and `--source-env` to the
  child explicitly, so a background copier never resolves config on its own;
- `test_real_archive_is_untouched` runs last and checks that nothing under `~/.session-index/archive` modified since
  the run started names a fixture session id or sits in an env folder named for a pytest tmp dir, so live A1
  activity during the run can't make it flaky. It never writes there.

Fixtures come from `tests/fixtures/`, with sidecar files added under a fixture session's folder. No test touches
the real DB, the real config, the real archive or a real projects dir. Under D9, if any function over the
complexity threshold needs changes, the work stops and the question goes back to the user.

## 0. Index-pass refactor (commit 0, `refactor:`)

- [x] 0.1 Pin today's pass behavior with characterization tests, and verify they pass on the unchanged code:
  - `backfill_all` and `index_incremental` stats keys and totals for new, unchanged, modified, moved,
    parser-stale and forced files;
  - the progress and summary lines;
  - the `source_env` patch on skipped rows;
  - `_prune_projects` running once per pass.
- [x] 0.2 Extract `_session_files()` and `_index_file(...)` (D6), and rewrite both passes over them. Verify:
  - both passes are under complexipy's threshold;
  - `indexer.py` doesn't grow;
  - the comparison reports IDENTICAL.

## 1. Resume card moves out of `cli.py` (commit 1, `refactor:`)

- [x] 1.1 Move into `session_index/resume.py`, bodies unchanged and names made public (D7), with the script-mode
  import pattern:
  - `_resume_command` and the `_format_resume_*` helpers from `cli.py`;
  - `last_messages` from `analyzer.py`, used only by the card.

  `_format_resume_meta` uses `cli._env_label`, so `_env_label` moves into `resume.py` too, as `env_label`. `cli.py`
  imports the helpers from there; `analyzer.py`'s lazy import and `tests/test_session_accounting.py` switch to
  `resume.env_label`, with no alias left in `cli.py`. Rewrite `lint-baseline.json` without `--allow-growth` to
  drop the private-usage entries this resolves; `just lint` must show no new findings. Update
  the tests' imports (`tests/test_resume.py::test_last_messages_on_missing_file_returns_empty` keeps its meaning).
  Verify:
  - the resume tests pass unchanged;
  - `cli.py` and `analyzer.py` shrink, and `search.py` is unchanged;
  - the comparison reports IDENTICAL.

## 2. The archive and its copies (commit 2, `feat:`)

- [x] 2.1 Write the copy tests and watch them fail:
  - the autouse conftest fixture and `test_real_archive_is_untouched` first;
  - `test_index_pass_archives_transcript_and_sidecar_files`;
  - `test_project_memory_is_not_archived`;
  - `test_sources_are_never_changed` (index pass and hooks here; extended in 4.1);
  - `test_unchanged_files_are_not_copied_again`;
  - `test_grown_transcript_appends_one_member`: the copy gains one gzip member, decompresses byte-exact to the
    longer transcript, and only the new bytes are read past the 4 KB tail check;
  - `test_rewritten_transcript_gets_a_full_copy`: a grown file whose last 4 KB copied changed is detected by the
    tail hash and copied in full as one member;
  - `test_subagent_transcript_appends_one_member` (`subagents/*.jsonl` follows the append and shrink rules);
  - `test_sidecar_change_gets_a_full_copy` (non-`.jsonl` files never append);
  - `test_sidecar_rewritten_shorter_updates_normally`;
  - `test_hash_chain_matches_a_recomputation` over a three-member copy, and equals the plain SHA-256 for one. Its
    expected values come from the literal formula in the test (`hashlib` on the raw bytes, H₁ = sha256(d₁),
    Hₖ = sha256(Hₖ₋₁ ‖ sha256(dₖ)), lowercase hex), never from the implementation;
  - `test_failed_append_is_truncated`: after an append that wrote but didn't commit, the copy's length and row
    are as before once the next append runs (file length and row only; the reader side is in group 3);
  - `test_crash_after_replace_gets_a_full_copy`: a copy replaced without its row being updated (the simulated
    crash) makes the next growth a full copy, not an append onto the wrong inode;
  - `test_full_copy_fsyncs_before_replace` (the temp file, then the folder);
  - `test_shrunk_transcript_keeps_its_copy`;
  - `test_interrupted_copy_keeps_the_old_one` (the temp write fails);
  - `test_interleaved_copies_land_once`: two copies started from the same row; the first to check lands, the
    other drops its work, and the next pass brings the copy current;
  - `test_racing_appends_land_once`: two appends from the same `source_size`, only the first lands;
  - `test_copy_past_64_members_is_recompressed`: one member after, identical bytes and plain SHA-256;
  - `test_recompress_keeps_a_copy_whose_chain_mismatches` (the copy is left and reported);
  - `test_file_io_holds_no_db_lock` (another connection can write while a copy holds the file lock);
  - `test_moved_archive_dir_is_refilled`: an emptied or relocated `archive_dir` gets every copy back on the next
    pass, with `archive_path` relative to it;
  - `test_same_env_name_does_not_collide`: two projects dirs both named `.claude/projects`, with a session of the
    same id in each, get separate folders and copies;
  - `test_sweep_removes_stale_temp_files` (older than an hour; a fresh one stays), and orphan copies with no row;
  - `test_archive_files_are_private` (folders 0700, files 0600);
  - `test_sidecar_walk_skips_symlinks_and_special_files`;
  - hook tests capture the `Popen` call and run its command in the foreground, except the real-process tests,
    which wait on the `Popen` that `spawn_copy` returns:
  - `test_session_end_spawns_the_copy_before_reindex`, `test_session_end_hook_archives_its_session`;
  - `test_pre_compact_copies_only_the_transcript`, and `test_pre_compact_spawns_without_a_topic`;
  - `test_hook_spawns_a_detached_copy`: `start_new_session=True`, stdio to `DEVNULL`, no wait, and `--db`,
    `--archive-dir` and `--source-env` passed;
  - `test_hook_returns_before_the_copy_finishes` (real process; the test holds `BEGIN IMMEDIATE` on the test DB
    so the copier can't finish until the hook has returned);
  - `test_hooks_spawned_copy_completes` (real process; the copy and row appear once the `Popen` exits);
  - `test_spawned_copy_runs_with_pythonsafepath_set` (set in the parent, removed for the child);
  - `test_hook_exits_0_when_the_spawn_fails` (one stderr line) and silent on success;
  - `test_copier_logs_failures` (one line each in `.copy-errors.log`, capped at 200);
  - `test_hook_without_the_table_still_writes_the_copy` (no row, no migration; the next pass adds it);
  - `test_copier_never_creates_a_db` (`mode=rw`; with no DB, the copy is written and no DB file appears);
  - `test_hook_source_path_matches_the_pass` (same `source_path` and `source_env` for the same file);
  - config tests for `archive_dir`, `SESSION_INDEX_ARCHIVE` and `archive_keep_days`: a wrong type, and
    `tests/test_config_records.py::test_keep_days_rejects_zero_negative_and_bool` (0, -1, true each fall back to keep-forever with a problem
    line).
- [x] 2.2 Implement:
  - schema step 15 and `schema.sql` (D2);
  - `sql/archive.sql` and the `ArchiveFile` record, with the `archive_ino`, `members`, `tail_offset` and
    `tail_sha256` columns (D2);
  - the `Config` fields and getters (D4);
  - `archive.sweep_session` (D1, D3): full copies, appends with the tail and inode checks and hash chain,
    recompression, the file lock and the started-from check;
  - `archive_store.open_copy`, the bounded reader (D3);
  - `archive_spawn.start_copy` and `spawn_copy`, returning the `Popen`, and `archive_spawn.py`'s `copy` script
    entry with `--db=`, `--archive-dir=` and `--source-env=` (D4);
  - `SessionIndexer`'s `archive_dir` parameter, and the call in `_index_file`, the only `indexer.py` changes;
  - the hook calls (D4), with `topic_capture.py` under 500 lines.

  Extend `tests/test_records.py` and `tests/test_sql_loader.py`'s coverage to the new queries. Verify the
  comparison: IDENTICAL, since an archive under a tmp `archive_dir` doesn't change output. Run the migration tests
  on a copy of an old DB.

## 3. Reads and rebuilds from the archive (commit 3, `feat:`)

- [x] 3.1 Write these tests (in `tests/test_archive_reads.py`) and watch them fail:
  - `test_reads_fall_back_to_the_archive`: search, context and resume output equal before and after moving the
    source away;
  - `test_resume_card_reads_the_archive_copy`;
  - `test_reads_ignore_bytes_past_the_valid_length` (an unfinished append's bytes never reach `readable`);
  - `test_reads_work_on_a_db_without_the_archive_table`: `find`, `recent`, `resume` and `context` on a DB at
    `user_version` 0, which stays at 0;
  - `test_forced_reindex_rebuilds_from_the_archive`: every table's rows equal a parse of the original, except
    `indexed_at` and `last_modified`;
  - `test_forced_reindex_keeps_a_moved_sessions_path`: a session moved to a new path, then `--force`, keeps its
    new `file_path` and content;
  - `test_rebuild_uses_the_rows_own_copy`: the same session id archived in two environments rebuilds from the
    copy whose `source_path` is the row's `file_path`;
  - `test_parser_stale_archived_row_is_rebuilt`;
  - `test_index_session_rebuilds_an_archived_session` (resolved through `sessions`);
  - `test_index_session_finds_a_hook_archived_session` (resolved through `archive_files`, never indexed);
  - `test_index_session_archived_prefix_is_ambiguous`;
  - `test_unarchived_row_without_source_stays_frozen`;
  - from review: `test_rebuild_skips_a_session_the_walk_visited`, `test_rebuild_skips_a_row_whose_source_exists`,
    `test_rebuild_fills_a_missing_source_env`, `test_unreadable_copy_is_reported_on_reads_only`,
    `test_index_session_indexed_prefix_without_copies_is_not_found`, `test_index_session_never_uses_another_envs_copy`
    and `test_index_session_picks_a_copy_by_projects_dir_order`.
- [x] 3.2 Implement `transcripts.readable(db_path, file_path)` (D5), `archive.rebuild_candidates` (D6), and the
  wrapped calls in `get_context`, `resume.py`, `index_session` and the rebuild loop's call site. `find_sessions`
  and `context_session` and their records don't change. Verify:
  - `extract_exchanges`, `last_messages` and `_parse_session` are unchanged (`git diff` shows none);
  - `indexer.py` and `analyzer.py` are within D9's budgets;
  - the comparison reports IDENTICAL.

## 4. `archive status`, `archive verify` and pruning (commit 4, `feat:`)

- [x] 4.1 Write these tests and watch them fail:
  - `test_archive_status_counts`, including the copy-errors count and latest line;
  - `test_status_counts_duplicate_copies` (a projects dir configured twice);
  - `test_status_and_verify_ignore_temp_files` (and `.lock` files and the copy-errors log);
  - `test_verify_passes_on_a_clean_archive`;
  - `test_verify_reports_a_corrupted_copy`;
  - `test_verify_reports_a_missing_copy`;
  - `test_verify_reports_an_unreadable_copy` (not valid gzip);
  - `test_verify_counts_a_changed_source_as_pending`;
  - `test_verify_checks_a_multi_member_copy` (the hash chain, and the whole stream against the source);
  - `test_verify_detects_a_dropped_member`: a member removed from a copy, each remaining member's CRC intact;
  - `test_verify_retries_once_when_the_inode_changes`;
  - `test_verify_repair_recopies_flagged_files_with_an_unchanged_source` (one whose source is gone stays
    flagged);
  - `test_verify_ignores_bytes_past_the_valid_length`;
  - `test_verify_without_recompress_leaves_the_archive_alone` (every copy's bytes and mtime unchanged);
  - `test_verify_recompress_leaves_one_member` (identical decompressed bytes, `members` = 1, plain SHA-256);
  - `test_status_and_verify_on_a_db_without_the_table` (empty archive, exit 0, no migration);
  - `test_prune_deletes_old_copies_without_a_source`;
  - `test_prune_keeps_copies_with_a_source`;
  - `test_prune_uses_the_transcript_mtime_without_an_end_time`;
  - `test_prune_is_per_environment` (same id in two environments, only one source gone);
  - `test_prune_never_deletes_outside_the_archive_dir` (a row whose `archive_path` resolves outside it);
  - `test_prune_retries_after_a_crash` (files unlinked first; a crash before the row deletes leaves rows the next
    prune retries);
  - `test_no_pruning_without_the_setting`;
  - `test_sources_are_never_changed`, extended to `verify` and a prune;
  - the A0d mapping tests extended to the two new subcommands, `--recompress` and `--repair`.
- [x] 4.2 Run the comparison first, then implement the subparser, records and handlers (D7, with
  `--recompress` and `--repair`) and pruning (D8), and
  add both `archive` commands to `scripts/cli_compare.sh`, so later comparisons include them. Verify:
  - `cli.py` hasn't grown past its size before group 1;
  - the comparison reports IDENTICAL for the existing commands.

## 5. Live check and wrap-up (commit 5, `docs:`)

- [x] 5.1 On a tmp copy of the live DB, with a tmp `archive_dir` (`SESSION_INDEX_DB` and `SESSION_INDEX_ARCHIVE`
  pointing at them):
  - record every source file's mtime and SHA-256;
  - run one index pass, and record its time and the archive's raw and compressed size;
  - run `sessions archive status`;
  - run `sessions archive verify`, which must report 0 mismatches;
  - record every source file's mtime and SHA-256 again, and check none changed. No `chmod` is used.

  Delete the tmp DB and the tmp archive afterwards.
- [x] 5.2 Update the docs:
  - `docs/DOMAIN.md`: the `archive_files` entity, invariant 2's archive exception, and invariant 4's readers,
    with a note that `archive.py` copies raw bytes but doesn't parse, so invariant 4 holds;
  - README: the archive, its config keys and the commands;
  - CLAUDE.md: architecture (`archive.py`, `transcripts.py`, `resume.py`) and test counts;
  - `docs/TECH-DEBT.md`: `backfill_all`/`index_incremental` done, and `extract_exchanges`/`format_context` moved
    to A2;
  - the roadmap: A1 done, and the retention open question answered.

## Workflow follow-up

- Ask before pushing, then open one PR (`--repo cearley/claude-session-index`). Leave release PR #3 open.
- After the PR merges, archive this change and check that `openspec/specs/session-archive/spec.md` exists.
