# session-indexing Specification

## Purpose

Defines how the indexer turns Claude Code transcript files into database rows: incremental, backfill, forced and single-session runs, re-parsing when the parser changes, and what happens to rows whose transcript is gone. Schema and invariants live in `docs/DOMAIN.md`.

## Requirements

### Requirement: Incremental indexing
`sessions index` with no flags SHALL scan every configured projects directory, parse each transcript that is new or needs a re-parse, leave the rest alone, and print one summary line with the counts of new/updated, unchanged and errored sessions. A transcript needs a re-parse when it has no row, its size or modification time changed, its row was parsed by an older parser version, or its recorded `file_path` no longer exists and the transcript was found at a different path (a move).

#### Scenario: Nothing to index
- **WHEN** the database already has sessions and the user runs `sessions index` against a projects directory with no new transcripts
- **THEN** the system SHALL print `Incremental: 0 new/updated, 0 unchanged, 0 errors`
- Source: `tests/test_cli_characterization.py::test_index_incremental_with_no_new_sessions`

#### Scenario: New or changed transcript picked up
- **WHEN** a transcript has no row yet, or its file size or modification time changed since it was last indexed
- **THEN** the system SHALL re-parse it and count it as new/updated
- Source: `tests/test_reindex_metadata.py::test_incremental_reparses_a_transcript_that_grew`

#### Scenario: Moved transcript picked up
- **WHEN** a transcript is moved to another project folder with its size and modification time unchanged, and the user runs `sessions index`
- **THEN** the system SHALL re-parse it, count it as new/updated, and record its new `file_path` and `project`
- Source: `tests/test_reindex_metadata.py::test_incremental_reparses_a_moved_transcript`

#### Scenario: Unchanged transcript skipped
- **WHEN** a transcript's size and modification time are unchanged, it was not moved, and its row was parsed by the current parser version
- **THEN** the system SHALL NOT re-parse it and SHALL count it as unchanged
- Source: `tests/test_parser_version.py::test_backfill_skips_unchanged_hash_and_current_version` (same `_needs_reparse` check as `index_incremental`)

#### Scenario: Same transcript reachable through two directories
- **WHEN** two configured projects directories reach the same transcript (for example one is a symlink to the other) and the user runs `sessions index` twice
- **THEN** the second pass SHALL count both as unchanged, because the recorded path still exists
- Source: `tests/test_reindex_metadata.py::test_same_file_reachable_twice_settles`

### Requirement: Backfill indexing
`sessions index --backfill` SHALL walk every transcript in every configured projects directory, re-parse the ones that need it (as defined under Incremental indexing), and report how many were indexed, unchanged and errored. A skipped row with no recorded environment SHALL have its environment filled in.

#### Scenario: Second backfill skips unchanged rows
- **WHEN** the user backfills twice with no transcript changes in between
- **THEN** the second pass SHALL index 0 sessions and skip each one
- Source: `tests/test_parser_version.py::test_backfill_skips_unchanged_hash_and_current_version`

#### Scenario: Moved transcript re-parsed
- **WHEN** a transcript is moved to another project folder with its size and modification time unchanged, and the user backfills
- **THEN** the system SHALL re-parse it and record its new `file_path`
- Source: `tests/test_reindex_metadata.py::test_backfill_reparses_a_moved_transcript`

#### Scenario: Environment filled in on skipped rows
- **WHEN** a backfill skips an up-to-date row that has no recorded environment
- **THEN** the system SHALL record the projects directory it was found under, without re-parsing
- Source: (untested) `session_index/indexer.py` `backfill_all`

### Requirement: Parser-version-driven re-parse
The system SHALL re-parse a row whose stored parser version is older than the current `PARSER_VERSION`, or missing, even when the transcript file is unchanged, and SHALL stamp every parsed row with the current version. Version 16 first records format observations, version 17 first indexes subagent transcripts and version 18 first records context footprints, so an older database has every session with a source or an archive copy re-parsed once.

#### Scenario: Fresh index stamps the current version
- **WHEN** a session is indexed
- **THEN** its row SHALL carry the current `PARSER_VERSION`
- Source: `tests/test_parser_version.py::test_fresh_index_stamps_current_parser_version`

#### Scenario: Stale version re-parsed
- **WHEN** a row's stored parser version is older than the current one and the file is unchanged
- **THEN** the next backfill SHALL re-parse it and stamp the current version
- Source: `tests/test_parser_version.py::test_backfill_reparses_when_stored_version_is_stale`

#### Scenario: Missing version counts as stale
- **WHEN** a row has no stored parser version (indexed before the column existed)
- **THEN** the next backfill SHALL re-parse it
- Source: `tests/test_parser_version.py::test_backfill_reparses_null_version_rows_from_before_the_column_existed`

#### Scenario: Upgrade to version 16 observes existing sessions
- **WHEN** a database last indexed at parser version 15 holds one session on disk and one only in the archive, and an incremental pass runs
- **THEN** both SHALL be re-parsed and stamped 16, and both SHALL have format observations
- Source: `tests/test_format_canary.py::test_upgrade_observes_disk_and_archived_sessions`

#### Scenario: Upgrade to version 17 indexes existing children
- **WHEN** a database last indexed at parser version 16 holds an unchanged session whose `subagents/` folder has two agent transcripts, and an incremental pass runs
- **THEN** the session SHALL be re-parsed and stamped 17, and both children SHALL be indexed
- Source: `tests/test_subagents.py::test_upgrade_indexes_existing_children`

#### Scenario: Upgrade to version 18 records footprints
- **WHEN** a database last indexed at parser version 17 holds one unchanged session on disk with a child and one session only in the archive, and an incremental pass runs
- **THEN** both sessions SHALL be re-parsed and stamped 18, and both sessions and the child SHALL have turns
- Source: `tests/test_footprint.py::test_upgrade_records_footprints` (written in this change)

### Requirement: Forced re-parse
`sessions index --force` SHALL re-parse every transcript found on disk regardless of file changes or parser version, with or without `--backfill`, and SHALL rebuild every indexed session whose transcript is gone but archived (session-archive: "A re-parse rebuilds an archived row").

#### Scenario: Forced backfill
- **WHEN** the user runs a forced backfill after a normal one
- **THEN** the system SHALL re-index every session and skip none
- Source: `tests/test_parser_version.py::test_force_reparses_everything_regardless_of_hash_or_version`

#### Scenario: Force without backfill
- **WHEN** the user runs `sessions index --force` without `--backfill`
- **THEN** the system SHALL run the incremental pass with every transcript treated as needing a re-parse
- Source: (untested) `session_index/cli.py` `_cmd_index`

#### Scenario: Forced re-index of an archived session
- **WHEN** an indexed session's transcript is gone but archived, and the user runs `sessions index --force`
- **THEN** the system SHALL rebuild that session's rows from the copy
- Source: `tests/test_archive_reads.py::test_forced_reindex_rebuilds_from_the_archive` (written in this change)

### Requirement: Single-session indexing
`sessions index --session <id>` SHALL index the one transcript whose filename is `<id>.jsonl` in any configured projects directory, or, when no such file exists and `<id>` is shorter than 36 characters, the one transcript whose filename starts with `<id>`, always re-parsing it. With no such file, it SHALL resolve `<id>` the same way through the indexed sessions, then the archive, and rebuild from the copy. It SHALL exit non-zero when nothing is found or indexed, or on an ambiguous prefix.

#### Scenario: Session indexed
- **WHEN** the user runs `sessions index --session basic-session` and that transcript exists
- **THEN** the system SHALL print `Indexed: basic-session`
- Source: `tests/test_cli_characterization.py::test_index_single_session`

#### Scenario: Prefix
- **WHEN** the user runs `sessions index --session basic-se` and only `basic-session.jsonl` starts with it
- **THEN** the system SHALL index `basic-session`
- Source: `tests/test_search_and_id_lookup.py::test_index_session_accepts_a_prefix`

#### Scenario: Full-length ID is not a prefix
- **WHEN** `<id>` is 36 characters or longer and no `<id>.jsonl` exists, but a transcript whose filename starts with `<id>` does
- **THEN** the system SHALL NOT index that transcript and SHALL report the session as not found
- Source: `tests/test_search_and_id_lookup.py::test_index_session_full_length_id_is_not_a_prefix`

#### Scenario: Ambiguous prefix
- **WHEN** the prefix matches transcripts for more than one session ID
- **THEN** the system SHALL print the `Ambiguous session ID` error (see session-search) to stderr and exit with status 1, indexing nothing
- Source: `tests/test_search_and_id_lookup.py::test_index_session_ambiguous_prefix_fails`, `tests/test_search_and_id_lookup.py::test_standalone_indexer_ambiguous_prefix_exits_cleanly` (the `session-index --index` entry point)

#### Scenario: Archived session indexed
- **WHEN** no transcript file matches `<id>`, but an indexed session does and its transcript is archived
- **THEN** the system SHALL rebuild that session from the copy and print `Indexed: <id>`
- Source: `tests/test_archive_reads.py::test_index_session_rebuilds_an_archived_session` (written in this change)

#### Scenario: Archived but never indexed
- **WHEN** no transcript file or indexed session matches `<id>`, but a transcript archived by a hook does
- **THEN** the system SHALL index that session from the copy
- Source: `tests/test_archive_reads.py::test_index_session_finds_a_hook_archived_session` (written in this change)

#### Scenario: Ambiguous archived prefix
- **WHEN** no transcript file matches the prefix, and it matches more than one archived session ID
- **THEN** the system SHALL print the `Ambiguous session ID` error to stderr and exit with status 1, indexing nothing
- Source: `tests/test_archive_reads.py::test_index_session_archived_prefix_is_ambiguous` (written in this change)

#### Scenario: Session not found
- **WHEN** no configured projects directory holds `<id>.jsonl` or a transcript starting with `<id>`, and no archive copy matches either
- **THEN** the system SHALL print `Session file not found: <id>` and `Failed to index: <id>` to stderr and exit with status 1
- Source: (untested) `session_index/indexer.py` `index_session`, `session_index/cli.py` `_cmd_index`

#### Scenario: Re-index replaces derived rows
- **WHEN** the same session is indexed twice
- **THEN** its per-session derived rows (for example per-model usage) SHALL be replaced, not duplicated
- Source: `tests/test_model_accuracy.py::test_reindexing_replaces_session_models_rows`

### Requirement: Rows whose transcript is gone stay frozen
The system SHALL keep a session's row when its transcript file no longer exists. When the transcript has no archive copy either, the system SHALL leave that row exactly as it was last parsed, since there is nothing to re-parse (see `docs/DOMAIN.md` invariant 2). When it has an archive copy, a due re-parse SHALL read the copy instead (session-archive: "A re-parse rebuilds an archived row").

#### Scenario: Transcript deleted after indexing
- **WHEN** a transcript with no archive copy is deleted from disk after it was indexed and the user runs `sessions index` or `sessions index --backfill`
- **THEN** the row SHALL remain, SHALL NOT be counted in that run's totals, and SHALL keep its old parser version and field values
- Source: `tests/test_archive_reads.py::test_unarchived_row_without_source_stays_frozen` (written in this change)

#### Scenario: Frozen row lacking newer measurements
- **WHEN** a frozen row predates a measurement (for example friction counts) and so has none
- **THEN** queries that rely on that measurement SHALL treat the row as unmeasured rather than zero
- Source: `tests/test_friction_signals.py::test_friction_leaves_out_rows_not_parsed_since_n8`

### Requirement: Hook-captured topics survive re-index
Re-indexing SHALL never delete or rewrite topics captured live by the hooks (`hook_*` sources). Topics drawn from compaction summaries SHALL be added only when the same topic text from the same source isn't already recorded for that session.

#### Scenario: Forced re-index keeps a periodic hook topic
- **WHEN** a session with a `hook_periodic` topic is re-indexed
- **THEN** the topic SHALL still be present with its original text and capture time
- Source: `tests/test_hook_topics_survive_reindex.py::test_hook_periodic_topic_survives_forced_reindex`

#### Scenario: Backfill keeps a session-end hook topic
- **WHEN** a backfill runs over a session that has a `hook_session_end` topic
- **THEN** that topic SHALL be unchanged afterward
- Source: `tests/test_hook_topics_survive_reindex.py::test_hook_session_end_topic_survives_backfill_rescan`

#### Scenario: Event log replaced while hook topics kept
- **WHEN** a forced backfill re-parses a session that has both an event log and a hook topic
- **THEN** the event log SHALL be rebuilt from the transcript, dropping stale rows, and the hook topic SHALL be kept
- Source: `tests/test_hook_topics_survive_reindex.py::test_forced_reindex_replaces_session_events_but_keeps_hook_topics`

#### Scenario: Compaction topics not duplicated
- **WHEN** an unchanged session with compaction summaries is indexed twice and then force re-parsed
- **THEN** no compaction-summary topic SHALL be recorded twice
- Source: `tests/test_hook_topics_survive_reindex.py::test_compaction_summary_topics_are_added_not_duplicated_on_reindex`

### Requirement: Session id collision warning
The system SHALL print a warning to stderr, then carry on with the write, when a session id is written from a different environment than the one it was previously indexed from. It SHALL NOT warn when the same environment re-indexes the session. The write SHALL replace the whole row, so afterwards the row's `file_path`, `project` and environment are the newer file's.

#### Scenario: Same id from another environment
- **WHEN** a session id already indexed from one projects directory is indexed again from a different one
- **THEN** stderr SHALL contain `WARNING` and the session id, the write SHALL proceed, and the row's `file_path` SHALL be the newer file's
- Source: `tests/test_parser_version.py::test_warns_on_cross_environment_session_id_collision`, `tests/test_reindex_metadata.py::test_collision_overwrite_updates_file_path`

#### Scenario: Same environment re-index
- **WHEN** a session is re-indexed from the same projects directory
- **THEN** no warning SHALL be printed
- Source: `tests/test_parser_version.py::test_no_warning_when_same_environment_reindexes`

### Requirement: Unreadable files and malformed lines
The system SHALL count a transcript that can't be read as an error and continue, SHALL skip individual lines that aren't valid JSON, and SHALL let a parsing bug inside a readable transcript propagate rather than hiding it.

#### Scenario: Missing or unreadable file
- **WHEN** the indexer is asked to parse a file that can't be opened
- **THEN** it SHALL print an error to stderr and produce no session for that file
- Source: `tests/test_error_handling.py::test_file_io_error_is_caught_and_returns_none`

#### Scenario: Malformed JSON line
- **WHEN** a transcript contains a line that isn't valid JSON
- **THEN** that line SHALL be skipped and the rest of the transcript indexed
- Source: (untested) `session_index/indexer.py` `_parse_session`

#### Scenario: Unexpected entry shape
- **WHEN** a readable transcript has an entry whose shape breaks the parser (for example a non-string custom title)
- **THEN** the error SHALL propagate instead of being swallowed
- Source: `tests/test_error_handling.py::test_bug_inside_scan_transcript_propagates_instead_of_being_swallowed`

### Requirement: A re-parse rewrites every session column
Whenever the system re-parses a transcript (incremental, backfill, forced or single-session), it SHALL overwrite every column of the session's row with the freshly parsed values, including `project`, `project_name`, `file_path` and `start_time`. A `project_names` config change SHALL reach an existing row on that row's next re-parse; a config change alone does not trigger one.

#### Scenario: project_names change reaches an existing row
- **WHEN** a session was indexed, its folder is then mapped to `Demo Renamed` in `project_names`, and the session is re-parsed
- **THEN** its `project_name` SHALL be `Demo Renamed`
- Source: `tests/test_reindex_metadata.py::test_reparse_updates_project_name`

#### Scenario: Start time changes
- **WHEN** a transcript's first entry is rewritten with an earlier timestamp and the session is re-parsed
- **THEN** its `start_time` SHALL be the new, earlier timestamp
- Source: `tests/test_reindex_metadata.py::test_reparse_updates_start_time`

### Requirement: First run indexes the resolved projects directories
Any `sessions` subcommand (bare `sessions` only prints help) SHALL run a full backfill first when the database is missing, has no sessions table, or has no sessions. This first-run backfill SHALL scan the same projects directories the command resolved: `--projects-dir` when given, otherwise the configured or discovered ones.

#### Scenario: First run honors --projects-dir
- **WHEN** the database is empty and the user runs `sessions --projects-dir /path/x recent`
- **THEN** the first-run backfill SHALL scan `/path/x`, and `recent` SHALL list the sessions found there
- Source: `tests/test_reindex_metadata.py::test_first_run_backfill_honors_projects_dir`

#### Scenario: Empty database on first command
- **WHEN** the user runs any `sessions` subcommand and the database has no sessions
- **THEN** the system SHALL print a first-run notice, backfill all sessions, and then run the command
- Source: `tests/test_reindex_metadata.py::test_ensure_indexed_backfills_the_given_dirs`, `tests/test_reindex_metadata.py::test_first_run_backfill_honors_projects_dir`

#### Scenario: Database already has sessions
- **WHEN** the database has at least one session
- **THEN** the system SHALL NOT backfill before running the command
- Source: `tests/test_reindex_metadata.py::test_ensure_indexed_leaves_a_populated_db_alone`

### Requirement: A parse records format observations with its rows
Every parse that writes a session's rows (an index pass, `sessions index --session`, the SessionEnd re-index, or a rebuild from an archive copy) SHALL record that transcript's format observations (format-canary) in the same write, and none when the rows fail to write. A failed observation write SHALL NOT stop the rows being written; one warning naming the session SHALL go to stderr. Observing SHALL NOT change any other table's rows or any command's output.

#### Scenario: Failed write records nothing
- **WHEN** writing a session's rows fails partway
- **THEN** none of its observations SHALL be recorded
- Source: `tests/test_format_canary.py::test_failed_upsert_rolls_back_observations` (written in this change)

#### Scenario: Failed observation write keeps the session
- **WHEN** writing a session's observations fails
- **THEN** its session rows SHALL still be written, one warning naming the session SHALL go to stderr, and the pass SHALL count it as indexed
- Source: `tests/test_format_canary.py::test_observation_failure_keeps_session_rows` (written in this change)

#### Scenario: Other tables unchanged
- **WHEN** the fixture set is indexed once normally and once with observing switched off
- **THEN** every table other than the two observation tables SHALL hold the same rows, except `indexed_at` and `last_modified`
- Source: `tests/test_format_canary.py::test_observing_changes_no_other_rows` (written in this change)
