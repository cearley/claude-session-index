# Spec Delta

## MODIFIED Requirements

### Requirement: Short project ids migrate without the transcript
When the index is opened for writing, the system SHALL move every session still on a pre-full-path short project id to a full-path id computed from its stored working directory, whether or not its transcript still exists, then upsert its project record (honoring `project_names`, with `first_seen` the earliest start of its sessions) and delete records no session references.

#### Scenario: Frozen row
- **WHEN** a session on the short id `demo project` has had its transcript deleted
- **THEN** opening the index SHALL move it to `/users/testuser/work/demo-project`, with a project record named `demo project` whose `first_seen` is the session's start, and the short-id record SHALL be gone
- Source: `tests/test_session_accounting.py::test_frozen_row_with_deleted_transcript_migrates_to_the_full_path_id`, `tests/test_session_accounting.py::test_migration_honors_project_names`

#### Scenario: Idempotent
- **WHEN** the index is opened again after a migration
- **THEN** sessions and project records SHALL be unchanged
- Source: `tests/test_session_accounting.py::test_migration_is_idempotent`

#### Scenario: Another writer holds the lock
- **WHEN** short ids remain and another process holds the database write lock past the busy timeout
- **THEN** opening the index SHALL still succeed, leave the short ids unchanged, and migrate them on a later open
- Source: `tests/test_session_accounting.py::test_migration_waits_while_another_writer_holds_the_lock`

## ADDED Requirements

### Requirement: The short-id migration runs once
The short-id migration SHALL run as a schema upgrade step, once per database. After it has committed, opening the index SHALL NOT check for short ids again.

#### Scenario: Runs only once
- **WHEN** the migration step has committed and a short id is later written to a session
- **THEN** opening the index again SHALL leave that id unchanged
- Source: `tests/test_schema_migrations.py::test_short_id_step_runs_once`
