# Spec Delta

## ADDED Requirements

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

## MODIFIED Requirements

### Requirement: Parser-version-driven re-parse
The system SHALL re-parse a row whose stored parser version is older than the current `PARSER_VERSION`, or missing, even when the transcript file is unchanged, and SHALL stamp every parsed row with the current version. Version 16 is the first to record format observations, so a database indexed by an earlier release has every session with a source or an archive copy re-parsed once.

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
- Source: `tests/test_format_canary.py::test_upgrade_observes_disk_and_archived_sessions` (written in this change)
