# Spec Delta

## MODIFIED Requirements

### Requirement: Parser-version-driven re-parse
The system SHALL re-parse a row whose stored parser version is older than the current `PARSER_VERSION`, or missing, even when the transcript file is unchanged, and SHALL stamp every parsed row with the current version. Version 16 first records format observations, version 17 first indexes subagent transcripts, version 18 first records context footprints and version 19 first records hook runs and guardrail hits, so an older database has every session with a source or an archive copy re-parsed once.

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

#### Scenario: Upgrade to version 19 records hooks
- **WHEN** a database last indexed at parser version 18 holds one unchanged session on disk whose child has a hook block, and one session only in the archive with hook runs, and an incremental pass runs
- **THEN** both sessions SHALL be re-parsed and stamped 19, the archived session SHALL have its hook runs, and the child SHALL have its guardrail hit and a `hook_block` event
- Source: `tests/test_hooks.py::test_upgrade_records_hooks` (written in this change)

