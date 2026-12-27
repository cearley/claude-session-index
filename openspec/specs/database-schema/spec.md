# database-schema Specification

## Purpose

Defines how the index database's schema is created, versioned and upgraded in place, so that every existing `sessions.db` keeps working across releases without being deleted or re-indexed.

## Requirements

### Requirement: A new database gets the current schema
When a writer opens a database file that has no tables, the system SHALL create every table and index of the current schema and record the latest schema version in it.

#### Scenario: First open
- **WHEN** a writer opens a database path that has no tables yet
- **THEN** the database SHALL have the current tables, columns and indexes, and its schema version SHALL be the latest
- Source: `tests/test_schema_migrations.py::test_fresh_db_is_at_latest_version`

### Requirement: Existing databases upgrade in place
When a writer opens a database created by any earlier release, the system SHALL bring it to the current schema without deleting it or losing rows, so that it matches a new database's tables, columns (names, types, defaults, constraints) and indexes. Column order MAY differ.

#### Scenario: Database from an earlier release
- **WHEN** a writer opens a database whose schema is that of any earlier release, holding session rows
- **THEN** its tables, columns and indexes SHALL match a new database's, and its session rows SHALL still be there
- Source: `tests/test_schema_migrations.py::test_pre_a0_db_upgrades_to_fresh_schema`

#### Scenario: Database from before schema versioning
- **WHEN** a writer opens a database with no recorded schema version
- **THEN** the system SHALL work out from its tables and columns which upgrades it already has and apply only the rest
- Source: `tests/test_schema_migrations.py::test_bootstrap_infers_version_from_columns`

### Requirement: Each upgrade step applies once
The system SHALL apply schema upgrade steps in order and advance the recorded version only after a step has committed. A step that cannot finish SHALL leave the version where it was, so the step runs again on the next writer open.

#### Scenario: Reopening an up-to-date database
- **WHEN** a writer opens a database that is already at the latest version
- **THEN** no upgrade step SHALL run
- Source: `tests/test_schema_migrations.py::test_steps_do_not_rerun_at_latest_version`

#### Scenario: Two writers upgrade at once
- **WHEN** two writers open the same unversioned database at the same time
- **THEN** the second SHALL continue from the first one's progress, and the recorded version SHALL never move backwards
- Source: `tests/test_schema_migrations.py::test_concurrent_bootstrap_does_not_move_the_version_back`

#### Scenario: A step fails partway
- **WHEN** an upgrade step raises before it commits
- **THEN** none of that step's changes SHALL persist, and the recorded version SHALL still be the one before it
- Source: `tests/test_schema_migrations.py::test_failed_step_rolls_back_and_keeps_version`

### Requirement: Unrecognized schemas are not modified
The system SHALL NOT change a database whose schema it can't place in its upgrade history (later changes present but earlier ones missing) or whose recorded version is newer than the release knows. The first SHALL fail with an error that names the problem; the second SHALL print a warning and continue.

#### Scenario: Columns out of history order
- **WHEN** a writer opens an unversioned database that has a later upgrade's column but lacks an earlier one
- **THEN** opening SHALL fail with an error naming the out-of-order step, and the database SHALL be unchanged
- Source: `tests/test_schema_migrations.py::test_columns_out_of_history_order_raise_a_clear_error`

#### Scenario: Newer database
- **WHEN** a writer opens a database whose recorded version is newer than the latest this release knows
- **THEN** the system SHALL print a warning naming both versions and leave the schema and version unchanged
- Source: `tests/test_schema_migrations.py::test_newer_db_version_warns_and_leaves_it_alone`

### Requirement: Reading does not change the schema
Opening the database for search, listing or analytics SHALL NOT create, alter or drop tables or columns. Only a writer (indexing, the LaunchAgent, the SessionEnd hook) SHALL upgrade the schema.

#### Scenario: Search on an older database
- **WHEN** the search connection opens a database
- **THEN** the database's schema and schema version SHALL be unchanged
- Source: `tests/test_schema_migrations.py::test_search_connect_does_not_change_schema`
