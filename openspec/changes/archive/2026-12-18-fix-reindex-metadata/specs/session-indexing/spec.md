## ADDED Requirements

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

## MODIFIED Requirements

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

## REMOVED Requirements

### Requirement: First run indexes automatically
**Reason**: It required the first-run backfill to ignore `--projects-dir`, which was a bug.
**Migration**: Replaced by "First run indexes the resolved projects directories". It has the same trigger and notice, but uses the directories the command resolved.
