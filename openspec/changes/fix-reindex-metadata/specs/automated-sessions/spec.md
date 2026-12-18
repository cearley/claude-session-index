## MODIFIED Requirements

### Requirement: Scratch, SDK and near-empty sessions are flagged automated
On each parse the system SHALL flag a session as automated when its working directory is `/tmp` or `/private/tmp` or a path under one of them (so `/tmpfoo` does not match), when its entrypoint is `sdk-cli`, or when it has at most one real user turn and touched no files. Field meanings are defined in `docs/DOMAIN.md` (Session, `is_automated`).

#### Scenario: Scratch directory
- **WHEN** a session's working directory is under `/tmp`
- **THEN** it SHALL be flagged automated
- Source: `tests/test_automated_sessions.py::test_tmp_cwd_is_flagged_automated`

#### Scenario: SDK entrypoint
- **WHEN** a session's entrypoint is `sdk-cli`
- **THEN** it SHALL be flagged automated
- Source: `tests/test_automated_sessions.py::test_sdk_entrypoint_is_flagged_automated`

#### Scenario: Near-empty session
- **WHEN** a session has one real user turn and touched no files
- **THEN** it SHALL be flagged automated
- Source: `tests/test_automated_sessions.py::test_trivial_session_with_no_edits_is_flagged_automated`

#### Scenario: Short session that touched a file
- **WHEN** a session has one real user turn but read a file
- **THEN** it SHALL NOT be flagged automated
- Source: `tests/test_automated_sessions.py::test_a_real_short_session_that_touched_a_file_is_not_automated`

#### Scenario: Ordinary interactive session
- **WHEN** a session has several real user turns from the CLI in a normal project folder
- **THEN** it SHALL NOT be flagged automated
- Source: `tests/test_automated_sessions.py::test_ordinary_multi_turn_session_is_not_automated`

#### Scenario: Directory that only starts with tmp
- **WHEN** a session's working directory is `/tmpfoo/project` or `/private/tmpfoo`
- **THEN** it SHALL NOT be flagged automated for that reason
- Source: `tests/test_reindex_metadata.py::test_tmp_lookalike_cwd_is_not_scratch`

#### Scenario: Scratch root itself
- **WHEN** a session's working directory is exactly `/tmp` or under `/private/tmp`
- **THEN** it SHALL be flagged automated
- Source: `tests/test_reindex_metadata.py::test_tmp_root_and_private_tmp_are_scratch`
