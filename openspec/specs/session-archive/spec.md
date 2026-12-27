# session-archive Specification

## Purpose

How the index keeps a compressed, byte-exact copy of each Claude Code session's files, so it survives Claude Code's
cleanup: when copies are made and replaced, what reads fall back to them, and how they're checked and pruned.

## Requirements

### Requirement: Every session's files are archived byte-exact
The system SHALL keep a compressed copy of each session's transcript and of every regular file in its sidecar folder, under the archive directory, in a folder per projects directory named for its environment and a hash of its path, then by project folder. A copy SHALL decompress to exactly the bytes it recorded. Per-project files outside a session's folder, symlinks and special files SHALL NOT be archived.

#### Scenario: Session with subagent and tool-result files
- **WHEN** an index pass runs over a session that has a transcript, a subagent transcript and a tool-result file
- **THEN** the archive SHALL hold a compressed copy of each of the three, each decompressing to its source's bytes
- Source: `tests/test_archive.py::test_index_pass_archives_transcript_and_sidecar_files` (written in this change)

#### Scenario: Project memory folder
- **WHEN** a project folder holds a `memory/` folder beside its sessions
- **THEN** nothing from `memory/` SHALL be archived
- Source: `tests/test_archive.py::test_project_memory_is_not_archived` (written in this change)

#### Scenario: Two projects directories with the same environment name
- **WHEN** two configured projects directories are both named `.claude/projects` and each holds a session with the same id
- **THEN** each session SHALL get its own copy in its own folder, and neither SHALL overwrite the other
- Source: `tests/test_archive.py::test_same_env_name_does_not_collide` (written in this change)

#### Scenario: Copies are private
- **WHEN** an index pass creates archive folders and copies
- **THEN** the folders SHALL have mode 0700 and the files mode 0600
- Source: `tests/test_archive.py::test_archive_files_are_private` (written in this change)

#### Scenario: Symlinks and special files
- **WHEN** a session's sidecar folder holds a symlink and a named pipe beside a regular file
- **THEN** only the regular file SHALL be archived
- Source: `tests/test_archive.py::test_sidecar_walk_skips_symlinks_and_special_files` (written in this change)

### Requirement: Source files are never changed
The system SHALL NOT write, move or delete any file under a projects directory while archiving, pruning, verifying, or reading from the archive.

#### Scenario: Archive, prune and verify leave sources untouched
- **WHEN** an index pass, `sessions archive verify` and a prune run over a projects directory
- **THEN** every source file's bytes and modified time SHALL be unchanged
- Source: `tests/test_archive.py::test_sources_are_never_changed` (written in this change)

### Requirement: Copies are made on every index pass
Every index pass SHALL copy each source file that has no copy yet, whose size or modified time changed since its last copy, or whose recorded copy is missing from the current archive directory. Copy locations SHALL be recorded relative to the archive directory. Leftover temporary files older than an hour, and copies in a session's sidecar folder with neither a row nor a source, SHALL be removed.

#### Scenario: Unchanged session is not copied again
- **WHEN** an index pass runs twice over a session that didn't change in between
- **THEN** the second pass SHALL leave its copies as they were
- Source: `tests/test_archive.py::test_unchanged_files_are_not_copied_again` (written in this change)

#### Scenario: Archive directory moved or emptied
- **WHEN** sessions were archived, and `archive_dir` then points at an empty folder
- **THEN** the next index pass SHALL copy every source file into the new folder
- Source: `tests/test_archive.py::test_moved_archive_dir_is_refilled` (written in this change)

#### Scenario: Stale temporary file
- **WHEN** a session's archive folder holds a temporary file older than an hour, or its sidecar folder a copy with neither a row nor a source
- **THEN** the next index pass SHALL delete it
- Source: `tests/test_archive.py::test_sweep_removes_stale_temp_files` (written in this change)

### Requirement: The hooks copy their own session in the background
Right after cleanup, before its topic and re-index, the SessionEnd hook SHALL start a detached background copy of its session's files without waiting. The PreCompact hook SHALL start one for the transcript whenever it finds it, topic or not. The copy SHALL record the same source and environment as a pass, and SHALL NOT create or migrate the DB. A hook SHALL exit 0, with one stderr line only if the copy can't start.

#### Scenario: SessionEnd archives its session
- **WHEN** the SessionEnd hook runs for a session with a transcript
- **THEN** the copy SHALL be started before the topic and re-index, the session's files SHALL be in the archive once it finishes, and the hook SHALL exit 0
- Source: `tests/test_archive.py::test_session_end_hook_archives_its_session`, `tests/test_archive.py::test_session_end_spawns_the_copy_before_reindex` (written in this change)

#### Scenario: PreCompact copies only the transcript
- **WHEN** the PreCompact hook runs for a session with a sidecar folder
- **THEN** only its transcript SHALL be copied
- Source: `tests/test_archive.py::test_pre_compact_copies_only_the_transcript` (written in this change)

#### Scenario: PreCompact with no topic
- **WHEN** the PreCompact hook finds the transcript but has no topic to write
- **THEN** it SHALL still start the copy
- Source: `tests/test_archive.py::test_pre_compact_spawns_without_a_topic` (written in this change)

#### Scenario: Hook returns before the copy finishes
- **WHEN** a hook starts a copy that is still running
- **THEN** the hook SHALL have returned and exited 0, and the copy SHALL then complete on its own
- Source: `tests/test_archive.py::test_hook_returns_before_the_copy_finishes`, `tests/test_archive.py::test_hooks_spawned_copy_completes`, `tests/test_archive.py::test_hook_spawns_a_detached_copy`, `tests/test_archive.py::test_spawned_copy_runs_with_pythonsafepath_set` (written in this change)

#### Scenario: Hook on a DB without the archive table
- **WHEN** a hook's copy runs against a DB that hasn't been migrated
- **THEN** the copy SHALL be written, no row SHALL be added, the DB SHALL stay unmigrated, and the next index pass SHALL add the row
- Source: `tests/test_archive.py::test_hook_without_the_table_still_writes_the_copy` (written in this change)

#### Scenario: Copy with no DB
- **WHEN** a hook's copy runs and the DB file doesn't exist
- **THEN** the copy SHALL be written and no DB file SHALL be created
- Source: `tests/test_archive.py::test_copier_never_creates_a_db` (written in this change)

#### Scenario: Background copy fails
- **WHEN** a background copy fails
- **THEN** it SHALL append one line to `.copy-errors.log` in the archive directory, which keeps its last 200 lines, and print nothing
- Source: `tests/test_archive.py::test_copier_logs_failures` (written in this change)

#### Scenario: Copy can't be started
- **WHEN** a hook fails to start its background copy
- **THEN** the hook SHALL print one line to stderr and exit 0
- Source: `tests/test_archive.py::test_hook_exits_0_when_the_spawn_fails` (written in this change)

#### Scenario: Hook and pass agree on the source
- **WHEN** a hook's copy and an index pass each copy the same file
- **THEN** both SHALL record the same source path and environment, leaving one row
- Source: `tests/test_archive.py::test_hook_source_path_matches_the_pass` (written in this change)

### Requirement: A grown transcript gets its new bytes appended, a shrunk one doesn't
When a `.jsonl` file has only grown since its last copy, confirmed by a hash of the last 4 KB copied and the copy's inode, the system SHALL append its new bytes as one more gzip member, reading only those bytes and that tail. Any other change SHALL get a full copy, except that a smaller `.jsonl` keeps its old copy and is reported as shrunk. No partial copy SHALL be readable, and an update SHALL land only if the row is unchanged since it began.

#### Scenario: Resumed session grows
- **WHEN** a session's transcript gains lines after it was archived, and an index pass runs
- **THEN** its copy SHALL gain exactly one gzip member and SHALL decompress byte-exact to the longer transcript
- Source: `tests/test_archive.py::test_grown_transcript_appends_one_member` (written in this change)

#### Scenario: Rewritten transcript
- **WHEN** a transcript has grown but its bytes where the last 4 KB copied were have changed
- **THEN** the tail hash SHALL detect it, and the copy SHALL be replaced by a full one-member copy of the new file
- Source: `tests/test_archive.py::test_rewritten_transcript_gets_a_full_copy` (written in this change)

#### Scenario: Transcript shrinks
- **WHEN** a session's transcript is shorter than its archived copy, and an index pass runs
- **THEN** the copy SHALL still decompress to the longer version, and `sessions archive status` SHALL count it as shrunk
- Source: `tests/test_archive.py::test_shrunk_transcript_keeps_its_copy` (written in this change)

#### Scenario: Interrupted copy
- **WHEN** writing a full copy or an appended member fails partway
- **THEN** the copy's valid length and its row SHALL be as before, and the next append SHALL cut any bytes left past that length
- Source: `tests/test_archive.py::test_interrupted_copy_keeps_the_old_one`, `tests/test_archive.py::test_failed_append_is_truncated` (written in this change)

#### Scenario: Crash after a replace, before its row
- **WHEN** a copy's file was replaced but its row wasn't updated, and the transcript then grows
- **THEN** the next copy SHALL be a full copy, not an append
- Source: `tests/test_archive.py::test_crash_after_replace_gets_a_full_copy` (written in this change)

#### Scenario: Interleaved copies
- **WHEN** two copies of one file start from the same row
- **THEN** only the first to check its row SHALL land, the other SHALL drop its work, and the next pass SHALL bring the copy up to date
- Source: `tests/test_archive.py::test_interleaved_copies_land_once`, `tests/test_archive.py::test_racing_appends_land_once` (written in this change)

#### Scenario: Subagent transcript grows
- **WHEN** a `subagents/*.jsonl` file gains lines after it was archived, and an index pass runs
- **THEN** its copy SHALL gain one gzip member
- Source: `tests/test_archive.py::test_subagent_transcript_appends_one_member` (written in this change)

#### Scenario: Sidecar file changes
- **WHEN** a non-`.jsonl` sidecar file changes, including when it is rewritten shorter
- **THEN** it SHALL get a full one-member copy of its new bytes
- Source: `tests/test_archive.py::test_sidecar_change_gets_a_full_copy`, `tests/test_archive.py::test_sidecar_rewritten_shorter_updates_normally` (written in this change)

### Requirement: Copies with many members are recompressed
When a copy holds more than 64 gzip members, the next index pass or background copy SHALL rewrite it as one member, and `sessions archive verify --recompress` SHALL do so for every multi-member copy that verifies. Recompression SHALL first recompute the hash chain, and on a mismatch SHALL leave the copy and report it. A recompressed copy SHALL decompress to identical bytes.

#### Scenario: Past 64 members
- **WHEN** a transcript's copy reaches 65 members, and an index pass runs
- **THEN** the copy SHALL hold one member and decompress to the same bytes as before
- Source: `tests/test_archive.py::test_copy_past_64_members_is_recompressed` (written in this change)

#### Scenario: verify --recompress
- **WHEN** `sessions archive verify --recompress` runs over a clean archive with multi-member copies
- **THEN** each SHALL then hold one member and decompress to the same bytes as before
- Source: `tests/test_archive_admin.py::test_verify_recompress_leaves_one_member` (written in this change)

#### Scenario: Chain mismatch
- **WHEN** a copy due for recompression doesn't match its recorded hash chain
- **THEN** it SHALL be left as it is and reported
- Source: `tests/test_archive.py::test_recompress_keeps_a_copy_whose_chain_mismatches` (written in this change)

### Requirement: Reads fall back to the archive when the source is gone
When a session's transcript no longer exists but has an archive copy, `sessions context` and `sessions resume` SHALL read the copy and SHALL print what they would have printed from the source. Search SHALL keep returning the session. Read commands SHALL work unchanged on a DB without the archive table, treating every session as having no copy, and SHALL NOT migrate it.

#### Scenario: Source moved away after archiving
- **WHEN** a fixture session is indexed and archived, and its transcript is then moved out of the projects directory
- **THEN** `sessions "<term>"`, `sessions context <id>` and `sessions resume` SHALL print the same output as before the move
- Source: `tests/test_archive_reads.py::test_reads_fall_back_to_the_archive` (written in this change)

#### Scenario: Unmigrated DB
- **WHEN** `sessions find`, `sessions recent`, `sessions resume` and `sessions context` run on a DB at `user_version` 0
- **THEN** each SHALL print what it printed before this change, and the DB SHALL stay at `user_version` 0
- Source: `tests/test_archive_reads.py::test_reads_work_on_a_db_without_the_archive_table` (written in this change)

#### Scenario: Bytes past the valid length
- **WHEN** a copy has bytes past its recorded length from an unfinished append, and its source is gone
- **THEN** `sessions context` and `sessions resume` SHALL read only the recorded copy
- Source: `tests/test_archive_reads.py::test_reads_ignore_bytes_past_the_valid_length` (written in this change)

### Requirement: A re-parse rebuilds an archived row
When a re-parse of a session is due (a forced re-index, or a row stamped by an older parser version), its row's recorded transcript is gone, and that exact path is archived, the system SHALL re-parse the copy, unless the pass already indexed that session from a file on disk. The rebuilt rows SHALL equal those parsed from the source, except `indexed_at` and `last_modified`.

#### Scenario: Forced re-index without the source
- **WHEN** a fixture session is archived, its transcript is moved away, and `sessions index --force` runs
- **THEN** the session's rows in every table SHALL equal those from parsing the original transcript, except `indexed_at` and `last_modified`
- Source: `tests/test_archive_reads.py::test_forced_reindex_rebuilds_from_the_archive` (written in this change)

#### Scenario: Session moved to a new path
- **WHEN** an archived session's transcript moves to a new path in a projects directory, and `sessions index --force` runs
- **THEN** its row SHALL keep the new path and the new file's content
- Source: `tests/test_archive_reads.py::test_forced_reindex_keeps_a_moved_sessions_path` (written in this change)

#### Scenario: Same session id in two environments
- **WHEN** the same session id is archived from two projects directories and the row's transcript is gone
- **THEN** the rebuild SHALL use the copy of the row's own path and environment
- Source: `tests/test_archive_reads.py::test_rebuild_uses_the_rows_own_copy` (written in this change)

#### Scenario: Row from an older parser
- **WHEN** an archived row without a source was stamped by an older parser version, and an index pass runs
- **THEN** the row SHALL be rebuilt from the copy
- Source: `tests/test_archive_reads.py::test_parser_stale_archived_row_is_rebuilt` (written in this change)

### Requirement: sessions archive status
`sessions archive status` SHALL print:
- the number of sessions and files archived;
- their raw and compressed size;
- how many archived sessions have no source left, and how many have shrunk;
- how many sessions are archived more than once;
- how many indexed sessions have neither a source nor a copy;
- how many background copies failed, and the latest failure.

It SHALL ignore temporary and lock files, and SHALL NOT migrate the DB.

#### Scenario: Status after archiving
- **WHEN** two fixture sessions are archived and one's transcript is then removed
- **THEN** `sessions archive status` SHALL report 2 sessions archived and 1 with no source left
- Source: `tests/test_archive_admin.py::test_archive_status_counts` (written in this change)

#### Scenario: Projects directory configured twice
- **WHEN** the same projects directory is reached through two configured paths
- **THEN** its sessions SHALL be archived once per path, and `status` SHALL count them as archived more than once
- Source: `tests/test_archive_admin.py::test_status_counts_duplicate_copies` (written in this change)

#### Scenario: DB without the archive table
- **WHEN** `sessions archive status` or `sessions archive verify` runs on a DB that hasn't been migrated
- **THEN** each SHALL report an empty archive and exit 0, and the DB SHALL stay unmigrated
- Source: `tests/test_archive_admin.py::test_status_and_verify_on_a_db_without_the_table` (written in this change)

#### Scenario: Temporary files
- **WHEN** an archive folder holds a temporary file
- **THEN** `status` SHALL leave it out of its counts, and `verify` SHALL NOT report it
- Source: `tests/test_archive_admin.py::test_status_and_verify_ignore_temp_files` (written in this change)

### Requirement: sessions archive verify
`sessions archive verify` SHALL check every copy, up to its recorded length, against its recorded hash chain, and against its source when that is unchanged since the copy, counting a changed source as pending. It SHALL print each mismatch, unreadable or missing copy and a summary, and exit 1 if any, else 0. It SHALL NOT change the archive unless given `--recompress` or `--repair`.

#### Scenario: Clean archive
- **WHEN** every copy matches its checksum and its unchanged source
- **THEN** `sessions archive verify` SHALL report 0 mismatches and exit 0
- Source: `tests/test_archive_admin.py::test_verify_passes_on_a_clean_archive` (written in this change)

#### Scenario: Corrupted copy
- **WHEN** an archived file's bytes are altered after it was made
- **THEN** `sessions archive verify` SHALL name that file and exit 1
- Source: `tests/test_archive_admin.py::test_verify_reports_a_corrupted_copy` (written in this change)

#### Scenario: Missing copy
- **WHEN** a row's copy has been deleted from the archive directory
- **THEN** `sessions archive verify` SHALL name it as missing and exit 1
- Source: `tests/test_archive_admin.py::test_verify_reports_a_missing_copy` (written in this change)

#### Scenario: Unreadable copy
- **WHEN** a copy is not valid gzip
- **THEN** `sessions archive verify` SHALL name it as unreadable and exit 1
- Source: `tests/test_archive_admin.py::test_verify_reports_an_unreadable_copy` (written in this change)

#### Scenario: Multi-member copy
- **WHEN** a transcript's copy holds three members and its source is unchanged
- **THEN** `sessions archive verify` SHALL check the whole decompressed stream against its checksum and its source, and exit 0
- Source: `tests/test_archive_admin.py::test_verify_checks_a_multi_member_copy`, `tests/test_archive.py::test_hash_chain_matches_a_recomputation` (written in this change)

#### Scenario: Verify leaves the archive alone
- **WHEN** `sessions archive verify` runs without `--recompress`
- **THEN** every copy's bytes and modified time SHALL be unchanged
- Source: `tests/test_archive_admin.py::test_verify_without_recompress_leaves_the_archive_alone` (written in this change)

#### Scenario: Dropped member
- **WHEN** one member is removed from a multi-member copy, each remaining member passing its CRC
- **THEN** `sessions archive verify` SHALL report a mismatch for that copy and exit 1
- Source: `tests/test_archive_admin.py::test_verify_detects_a_dropped_member` (written in this change)

#### Scenario: Unfinished append
- **WHEN** a copy has bytes past its recorded length
- **THEN** `sessions archive verify` SHALL check only the recorded length and SHALL NOT report a mismatch for it
- Source: `tests/test_archive_admin.py::test_verify_ignores_bytes_past_the_valid_length` (written in this change)

#### Scenario: verify --repair
- **WHEN** `sessions archive verify --repair` runs with one corrupted copy whose source is unchanged, and one whose source is gone
- **THEN** the first SHALL get a fresh full copy, and the second SHALL stay reported
- Source: `tests/test_archive_admin.py::test_verify_repair_recopies_flagged_files_with_an_unchanged_source` (written in this change)

#### Scenario: Source changed since its copy
- **WHEN** a source file has changed since its copy was made, and the copy matches its checksum
- **THEN** `sessions archive verify` SHALL count it as pending, not a mismatch, and exit 0
- Source: `tests/test_archive_admin.py::test_verify_counts_a_changed_source_as_pending` (written in this change)

### Requirement: Optional pruning by age
When `archive_keep_days` is a whole number of 1 or more, an index pass SHALL delete the copies of each session, per environment, that has no source left and whose last activity (its end time or its transcript's modified time, whichever is later) is older than that many days, keeping its index row. Otherwise copies SHALL be kept forever. A session with a source SHALL never be pruned, and nothing outside the archive directory SHALL be deleted.

#### Scenario: Old session without a source
- **WHEN** `archive_keep_days` is 30, and an archived session's transcript is gone and its last activity was 40 days ago
- **THEN** the next index pass SHALL delete its copies, and its row SHALL remain searchable
- Source: `tests/test_archive_admin.py::test_prune_deletes_old_copies_without_a_source` (written in this change)

#### Scenario: Source still present
- **WHEN** `archive_keep_days` is 30, and an archived session's transcript still exists, with its last activity 40 days ago
- **THEN** its copies SHALL be kept
- Source: `tests/test_archive_admin.py::test_prune_keeps_copies_with_a_source` (written in this change)

#### Scenario: No end time
- **WHEN** `archive_keep_days` is 30, and an archived session without a source has no end time, so its last activity is its transcript's modified time, 40 days ago
- **THEN** the next index pass SHALL delete its copies
- Source: `tests/test_archive_admin.py::test_prune_uses_the_transcript_mtime_without_an_end_time` (written in this change)

#### Scenario: Same session id in two environments
- **WHEN** a session id is archived in two environments, and only one environment's source is gone
- **THEN** only that environment's copies SHALL be pruned
- Source: `tests/test_archive_admin.py::test_prune_is_per_environment` (written in this change)

#### Scenario: Recorded path outside the archive
- **WHEN** a row's recorded copy resolves to a path outside the archive directory
- **THEN** pruning SHALL NOT delete that file
- Source: `tests/test_archive_admin.py::test_prune_never_deletes_outside_the_archive_dir` (written in this change)

#### Scenario: Crash during a prune
- **WHEN** a prune has unlinked a session's copies and stops before deleting their rows
- **THEN** the next index pass SHALL delete the rows it left behind
- Source: `tests/test_archive_admin.py::test_prune_retries_after_a_crash` (written in this change)

#### Scenario: No setting
- **WHEN** `archive_keep_days` isn't set
- **THEN** no copies SHALL be pruned
- Source: `tests/test_archive_admin.py::test_no_pruning_without_the_setting` (written in this change)

#### Scenario: Invalid setting
- **WHEN** `archive_keep_days` is 0, -1 or `true`
- **THEN** the system SHALL report a config problem and keep copies forever
- Source: `tests/test_config_records.py::test_keep_days_rejects_zero_negative_and_bool` (written in this change)
