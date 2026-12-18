# session-indexing Specification

## Purpose

Defines how the indexer turns Claude Code transcript files into database rows: incremental, backfill, forced and single-session runs, re-parsing when the parser changes, and what happens to rows whose transcript is gone. Schema and invariants live in `docs/DOMAIN.md`.

## Requirements

### Requirement: Incremental indexing
`sessions index` with no flags SHALL scan every configured projects directory, parse each transcript that is new or needs a re-parse, leave the rest alone, and print one summary line with the counts of new/updated, unchanged and errored sessions.

#### Scenario: Nothing to index
- **WHEN** the database already has sessions and the user runs `sessions index` against a projects directory with no new transcripts
- **THEN** the system SHALL print `Incremental: 0 new/updated, 0 unchanged, 0 errors`
- Source: `tests/test_cli_characterization.py::test_index_incremental_with_no_new_sessions`

#### Scenario: New or changed transcript picked up
- **WHEN** a transcript has no row yet, or its file size or modification time changed since it was last indexed
- **THEN** the system SHALL re-parse it and count it as new/updated
- Source: (untested) `session_index/indexer.py` `index_incremental`, `_needs_reparse`, `_file_hash`

#### Scenario: Unchanged transcript skipped
- **WHEN** a transcript's size and modification time are unchanged and its row was parsed by the current parser version
- **THEN** the system SHALL NOT re-parse it and SHALL count it as unchanged
- Source: `tests/test_parser_version.py::test_backfill_skips_unchanged_hash_and_current_version` (same `_needs_reparse` check as `index_incremental`)

### Requirement: Backfill indexing
`sessions index --backfill` SHALL walk every transcript in every configured projects directory, re-parse the ones that need it, and report how many were indexed, unchanged and errored. A skipped row with no recorded environment SHALL have its environment filled in.

#### Scenario: Second backfill skips unchanged rows
- **WHEN** the user backfills twice with no transcript changes in between
- **THEN** the second pass SHALL index 0 sessions and skip each one
- Source: `tests/test_parser_version.py::test_backfill_skips_unchanged_hash_and_current_version`

#### Scenario: Environment filled in on skipped rows
- **WHEN** a backfill skips an up-to-date row that has no recorded environment
- **THEN** the system SHALL record the projects directory it was found under, without re-parsing
- Source: (untested) `session_index/indexer.py` `backfill_all`

### Requirement: First run indexes automatically
Any `sessions` subcommand (bare `sessions` only prints help) SHALL run a full backfill first when the database is missing, has no sessions table, or has no sessions. This first-run backfill SHALL use the configured or discovered projects directories, not `--projects-dir`.

#### Scenario: First run ignores --projects-dir
- **WHEN** the database is empty and the user runs `sessions --projects-dir /path/x recent`
- **THEN** the first-run backfill SHALL scan the configured or discovered directories, not `/path/x`
- Source: (untested) `session_index/cli.py:1019`, `session_index/config.py:273`; worked around in `tests/test_cli_characterization.py:366-369`

#### Scenario: Empty database on first command
- **WHEN** the user runs any `sessions` subcommand and the database has no sessions
- **THEN** the system SHALL print a first-run notice, backfill all sessions, and then run the command
- Source: (untested) `session_index/config.py` `ensure_indexed`, called from `session_index/cli.py` `main`

### Requirement: Parser-version-driven re-parse
The system SHALL re-parse a row whose stored parser version is older than the current `PARSER_VERSION`, or missing, even when the transcript file is unchanged, and SHALL stamp every parsed row with the current version.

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

### Requirement: Forced re-parse
`sessions index --force` SHALL re-parse every transcript found on disk regardless of file changes or parser version, with or without `--backfill`.

#### Scenario: Forced backfill
- **WHEN** the user runs a forced backfill after a normal one
- **THEN** the system SHALL re-index every session and skip none
- Source: `tests/test_parser_version.py::test_force_reparses_everything_regardless_of_hash_or_version`

#### Scenario: Force without backfill
- **WHEN** the user runs `sessions index --force` without `--backfill`
- **THEN** the system SHALL run the incremental pass with every transcript treated as needing a re-parse
- Source: (untested) `session_index/cli.py` `_cmd_index`

### Requirement: Single-session indexing
`sessions index --session <id>` SHALL index the one transcript whose filename is `<id>.jsonl` in any configured projects directory, always re-parsing it, and SHALL exit non-zero when it can't be found or indexed.

#### Scenario: Session indexed
- **WHEN** the user runs `sessions index --session basic-session` and that transcript exists
- **THEN** the system SHALL print `Indexed: basic-session`
- Source: `tests/test_cli_characterization.py::test_index_single_session`

#### Scenario: Session not found
- **WHEN** no configured projects directory holds `<id>.jsonl`
- **THEN** the system SHALL print `Session file not found: <id>` and `Failed to index: <id>` to stderr and exit with status 1
- Source: (untested) `session_index/indexer.py` `index_session`, `session_index/cli.py` `_cmd_index`

#### Scenario: Re-index replaces derived rows
- **WHEN** the same session is indexed twice
- **THEN** its per-session derived rows (for example per-model usage) SHALL be replaced, not duplicated
- Source: `tests/test_model_accuracy.py::test_reindexing_replaces_session_models_rows`

### Requirement: Rows whose transcript is gone stay frozen
The system SHALL keep a session's row when its transcript file no longer exists, and SHALL leave that row exactly as it was last parsed, since there is nothing to re-parse (see `docs/DOMAIN.md` invariant 2).

#### Scenario: Transcript deleted after indexing
- **WHEN** a transcript is deleted from disk after it was indexed and the user runs `sessions index` or `sessions index --backfill`
- **THEN** the row SHALL remain, SHALL NOT be counted in that run's totals, and SHALL keep its old parser version and field values
- Source: (untested) `session_index/indexer.py` `index_incremental`, `backfill_all` (both only visit files on disk)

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
- **WHEN** an unchanged session with compaction summaries is indexed twice
- **THEN** no compaction-summary topic SHALL be recorded twice
- Source: (untested) `session_index/indexer.py:688-704`. The cited `tests/test_hook_topics_survive_reindex.py::test_compaction_summary_topics_are_added_not_duplicated_on_reindex` asserts only that row ids are unique, which is always true

### Requirement: Session id collision warning
The system SHALL print a warning to stderr, then carry on with the write, when a session id is written from a different environment than the one it was previously indexed from. It SHALL NOT warn when the same environment re-indexes the session.

#### Scenario: Same id from another environment
- **WHEN** a session id already indexed from one projects directory is indexed again from a different one
- **THEN** stderr SHALL contain `WARNING` and the session id, and the write SHALL proceed
- Source: `tests/test_parser_version.py::test_warns_on_cross_environment_session_id_collision`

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
