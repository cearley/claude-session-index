# Spec Delta

## MODIFIED Requirements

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
