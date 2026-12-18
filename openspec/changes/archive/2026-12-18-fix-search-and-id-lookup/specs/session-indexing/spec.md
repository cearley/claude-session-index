## MODIFIED Requirements

### Requirement: Single-session indexing
`sessions index --session <id>` SHALL index the one transcript whose filename is `<id>.jsonl` in any configured projects directory, or, when no such file exists and `<id>` is shorter than 36 characters, the one transcript whose filename starts with `<id>`, always re-parsing it. It SHALL exit non-zero when the transcript can't be found or indexed, or when the prefix matches more than one transcript.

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

#### Scenario: Session not found
- **WHEN** no configured projects directory holds `<id>.jsonl` or a transcript starting with `<id>`
- **THEN** the system SHALL print `Session file not found: <id>` and `Failed to index: <id>` to stderr and exit with status 1
- Source: (untested) `session_index/indexer.py` `index_session`, `session_index/cli.py` `_cmd_index`

#### Scenario: Re-index replaces derived rows
- **WHEN** the same session is indexed twice
- **THEN** its per-session derived rows (for example per-model usage) SHALL be replaced, not duplicated
- Source: `tests/test_model_accuracy.py::test_reindexing_replaces_session_models_rows`
