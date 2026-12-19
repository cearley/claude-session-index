# Spec Delta

## ADDED Requirements

### Requirement: SessionEnd announces new format drift once
After it re-indexes a transcript it found, `SessionEnd` SHALL emit exactly one line for the user when unknown, unacknowledged format values exist that have never been announced (format-canary). The line SHALL give their count and the lowest version they were seen in, and point to `sessions doctor format`. Those values SHALL then count as announced, and no later `SessionEnd` SHALL announce them again. No other hook event and no index pass SHALL print the notice.

#### Scenario: Drift announced once
- **WHEN** the drift fixture has been indexed and `SessionEnd` fires twice
- **THEN** the first SHALL print one notice line naming two values, and the second SHALL print nothing
- Source: `tests/test_format_canary.py::test_session_end_announces_once` (written in this change)

#### Scenario: Announced values stay listed
- **WHEN** a value has been announced but not acknowledged
- **THEN** `sessions doctor format` SHALL still list it
- Source: `tests/test_format_canary.py::test_announcing_does_not_acknowledge` (written in this change)

#### Scenario: Transcript not found
- **WHEN** `SessionEnd` fires for a session whose transcript can't be found, while unannounced values exist
- **THEN** nothing SHALL be announced, and the next `SessionEnd` that re-indexes a transcript SHALL announce them
- Source: `tests/test_format_canary.py::test_no_notice_without_transcript` (written in this change)

### Requirement: The drift notice is otherwise silent
With nothing to announce, or on any failure (no database, a database without the observation tables, a busy or unreadable database), the hook SHALL print nothing on the notice path, SHALL NOT create or upgrade the database through it, and SHALL give up on a busy database within a fraction of a second rather than wait out the hook's time budget.

#### Scenario: No drift, no output
- **WHEN** `SessionEnd` fires and every recorded value is known or acknowledged
- **THEN** the hook SHALL print nothing to stdout or stderr
- Source: `tests/test_format_canary.py::test_session_end_silent_without_drift` (written in this change)

#### Scenario: Database without the tables, or missing
- **WHEN** `SessionEnd` fires and the database doesn't exist, or exists without the observation tables
- **THEN** the hook SHALL print nothing on the notice path, SHALL NOT create the database file through it, and SHALL leave the schema unchanged
- Source: `tests/test_format_canary.py::test_notice_never_creates_or_migrates` (written in this change)

#### Scenario: Busy database
- **WHEN** another process holds the database's write lock while the notice runs
- **THEN** the hook SHALL print nothing within half a second, the values SHALL stay unannounced, and a later `SessionEnd` SHALL announce them
- Source: `tests/test_format_canary.py::test_notice_on_busy_db_retries_later` (written in this change)

#### Scenario: Index pass is silent about drift
- **WHEN** `sessions index` records new unknown values
- **THEN** its output SHALL be unchanged, and the values SHALL remain unannounced for the next `SessionEnd`
- Source: `tests/test_format_canary.py::test_index_pass_prints_no_notice` (written in this change)
