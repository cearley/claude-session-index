# format-canary Specification

## Purpose

How the index notices that Claude Code's transcript format has changed: what it records about each transcript's
shape, and how values not on its known list are reported and acknowledged.

## Requirements

### Requirement: Every parse records the transcript's format values
Each time a transcript is parsed, the system SHALL record each format value it holds, keyed by the Claude Code version it was seen in, with the earliest and latest time it was seen and a sample session id.

#### Scenario: Unknown entry type and unknown field
- **WHEN** a session whose entries carry version `9.9.9` holds an entry of a type not on the known list and an `assistant` entry with a top-level field not on the known list
- **THEN** both values SHALL be recorded under version `9.9.9`, with that session as their sample
- Source: `tests/test_format_canary.py::test_unknown_type_and_field_are_recorded` (written in this change)

### Requirement: What counts as a format value
Format values SHALL be entry types; subtypes (a `system` entry's subtype, and an `attachment` entry's attachment type); content-block types, per entry type; and field names, per entry type: top-level keys, and the keys of an entry's `message` and `message.usage`. Nothing deeper SHALL be recorded. A malformed entry SHALL be recorded as what it is, never raise.

#### Scenario: Subtypes, blocks, message and usage keys
- **WHEN** a transcript holds a `system` entry with a subtype, an `attachment` entry, an `assistant` entry with `tool_use` and `text` blocks, a `message.usage` object, and a key nested inside a tool input
- **THEN** the subtype, the attachment type, both block types, the `message` keys and the `message.usage` keys SHALL be recorded, and the tool-input key SHALL NOT be
- Source: `tests/test_format_shape.py::test_values_of_each_kind` (written in this change)

#### Scenario: Malformed entries
- **WHEN** a transcript holds an entry with no string `type`, an entry whose `message` isn't an object, and a content block that isn't an object
- **THEN** parsing SHALL succeed, the first SHALL be recorded as type `(missing)`, and the others SHALL add no block or message values
- Source: `tests/test_format_shape.py::test_malformed_entries_are_values_not_errors` (written in this change)

#### Scenario: Oversized values
- **WHEN** a transcript yields a value longer than 120 characters, or more than 2,000 distinct values
- **THEN** the value SHALL be cut to 120 characters, and values past the 2,000th SHALL be dropped
- Source: `tests/test_format_shape.py::test_value_length_and_count_caps` (written in this change)

### Requirement: Values are keyed by the version they appear in
A value's version SHALL be its entry's own version when that is a non-empty string, otherwise its session's most common version, and otherwise none. A value's time SHALL be its entry's timestamp, otherwise the session's start, and otherwise none.

#### Scenario: Entry without a version
- **WHEN** an entry with no `version` field appears in a session whose most common version is `2.1.350`
- **THEN** its values SHALL be recorded under `2.1.350`
- Source: `tests/test_format_shape.py::test_entry_without_version_takes_session_version` (written in this change)

#### Scenario: Empty version string
- **WHEN** an entry carries `version: ""` in a session that has no other version, and a second session with no version at all holds the same value
- **THEN** both SHALL be recorded under no version, as one value, and both sessions SHALL index without error
- Source: `tests/test_format_canary.py::test_empty_version_is_no_version` (written in this change)

### Requirement: Observations accumulate
Re-parsing a session SHALL only widen what is recorded: a value's earliest time can only get earlier and its latest only later, and a missing time SHALL never replace a recorded one. A value's sample SHALL be the session with its latest sighting. No re-index, prune of archive copies, or deleted transcript SHALL remove a recorded value.

#### Scenario: Re-parse doesn't duplicate
- **WHEN** the same session is indexed twice, the second time with `--force`
- **THEN** each of its values SHALL be recorded once per version, with unchanged times
- Source: `tests/test_format_canary.py::test_reparse_does_not_duplicate_observations` (written in this change)

#### Scenario: Later session becomes the sample
- **WHEN** a value is recorded from one session and then from another session that saw it later
- **THEN** the later session SHALL become the value's sample, and the value's earliest time SHALL stay the first session's
- Source: `tests/test_format_canary.py::test_latest_sighting_is_the_sample` (written in this change)

#### Scenario: Sighting without a time
- **WHEN** a value with recorded times is seen again in a transcript that has no timestamps
- **THEN** its recorded times and sample SHALL be unchanged
- Source: `tests/test_format_canary.py::test_timeless_sighting_keeps_times` (written in this change)

#### Scenario: Deleted transcript and pruned copy
- **WHEN** a session's transcript is deleted and its archive copies are pruned
- **THEN** the values recorded from it SHALL remain
- Source: `tests/test_format_canary.py::test_observations_survive_deletion_and_prune` (written in this change)

### Requirement: Archived sessions are observed
When a session whose transcript is gone is rebuilt from its archive copy, its format values SHALL be recorded under its own session id, as for a parse of the transcript.

#### Scenario: Rebuild from a copy
- **WHEN** a session is archived, its transcript is moved away, and a re-parse is due
- **THEN** its format values SHALL be recorded with its session id as the sample, the same as from the original transcript
- Source: `tests/test_format_canary.py::test_rebuild_from_archive_records_observations` (written in this change)

### Requirement: The known-value list ships with the package
The system SHALL ship a list of known format values, one `kind value` per line, sorted and without duplicates, readable both from the installed package and in script mode. A value is unknown when it has been recorded, isn't on the list, and hasn't been acknowledged.

#### Scenario: List is well-formed
- **WHEN** the list is loaded
- **THEN** every line SHALL name one of the four kinds, and the lines SHALL be sorted and unique
- Source: `tests/test_format_canary.py::test_known_list_is_sorted_unique_and_typed` (written in this change)

#### Scenario: Fixtures hold no drift
- **WHEN** every transcript fixture except the drift fixture is observed
- **THEN** every value SHALL be on the known list or the tests' own allowlist of synthetic-fixture values
- Source: `tests/test_format_canary.py::test_fixture_values_are_all_known` (written in this change)

### Requirement: `sessions doctor format` lists unreviewed values
`sessions doctor format` SHALL list every unknown, unacknowledged value with its kind, its value, the earliest date and lowest version it was seen in, and a short sample session id, ordered by first-seen date. The subtypes, blocks and fields of an unknown entry type SHALL be counted on that type's line, not listed separately.

#### Scenario: Drift fixture reported
- **WHEN** the drift fixture (an unknown entry type with its own fields, and an unknown field on an `assistant` entry) is indexed and `sessions doctor format` runs
- **THEN** it SHALL list the unknown type, with a count of its fields, and the unknown field, each with version, date and sample, and SHALL NOT list the unknown type's fields as their own lines
- Source: `tests/test_format_canary.py::test_doctor_format_reports_drift_fixture` (written in this change)

#### Scenario: Value seen in several versions
- **WHEN** an unknown value is recorded under `2.1.9`, `2.1.10` and a version that isn't numeric
- **THEN** it SHALL be listed once, with `2.1.9` as its version
- Source: `tests/test_format_canary.py::test_lowest_version_compares_numerically` (written in this change)

### Requirement: The report states its coverage and its empty case
Above the list, `sessions doctor format` SHALL print how many indexed sessions have been observed, out of all indexed sessions. With nothing to list it SHALL say there is no format drift. `--all` SHALL also list acknowledged values and when they were acknowledged. The report SHALL never change the schema; against a database no writer has upgraded, it SHALL say there are no observations yet and to run `sessions index`.

#### Scenario: No drift
- **WHEN** only fixtures with known values are indexed
- **THEN** it SHALL print the no-drift line and the coverage line, and exit 0
- Source: `tests/test_format_canary.py::test_doctor_format_without_drift` (written in this change)

#### Scenario: Coverage
- **WHEN** some indexed sessions were last parsed before observations began
- **THEN** the coverage line SHALL count only the sessions parsed since
- Source: `tests/test_format_canary.py::test_coverage_counts_observed_sessions` (written in this change)

#### Scenario: Database not yet upgraded
- **WHEN** `sessions doctor format` runs against a database with sessions but without the observation tables
- **THEN** it SHALL print that there are no observations yet and to run `sessions index`, exit 0, and leave the schema unchanged
- Source: `tests/test_format_canary.py::test_doctor_format_on_unmigrated_db` (written in this change)

#### Scenario: Not taken as a search
- **WHEN** the user runs `sessions doctor format`
- **THEN** the report SHALL run, not a search for "doctor format"
- Source: `tests/test_format_canary.py::test_doctor_is_a_subcommand` (written in this change)

### Requirement: `--ack` marks values reviewed
`sessions doctor format --ack` SHALL acknowledge every listed row, and `--ack VALUE ...` exactly the named rows, accepting `kind:value` where a value alone is ambiguous. Acknowledging a row SHALL acknowledge everything that row shows: for an entry type, the type and every subtype, block and field recorded under it at that moment. The command SHALL print the rows it acknowledged.

#### Scenario: Ack all, then nothing listed
- **WHEN** the drift fixture is indexed and `sessions doctor format --ack` runs
- **THEN** it SHALL print both rows as acknowledged, a following `sessions doctor format` SHALL report no drift, and `--all` SHALL show them as acknowledged
- Source: `tests/test_format_canary.py::test_ack_all_clears_the_report` (written in this change)

#### Scenario: Ack one value
- **WHEN** two values are listed and `--ack` names one of them
- **THEN** only the other SHALL still be listed
- Source: `tests/test_format_canary.py::test_ack_named_value_only` (written in this change)

#### Scenario: Ack a type by name
- **WHEN** the drift fixture is indexed and `--ack` names its unknown entry type
- **THEN** neither the type nor any of its fields SHALL be listed afterwards, and the unknown `assistant` field SHALL still be
- Source: `tests/test_format_canary.py::test_ack_named_type_covers_its_parts` (written in this change)

### Requirement: Acknowledgements hold across versions and fail safely
An acknowledgement SHALL apply to the value in every version, current and later. It SHALL NOT cover a field or block first recorded under an acknowledged type after the acknowledgement. If any named value isn't a listed row, the command SHALL print an error naming it, exit 1, and acknowledge nothing. `--ack` SHALL never upgrade the database itself.

#### Scenario: Later version of an acknowledged value
- **WHEN** an acknowledged value is recorded again under a newer version
- **THEN** it SHALL NOT be listed
- Source: `tests/test_format_canary.py::test_ack_covers_later_versions` (written in this change)

#### Scenario: New field on an acknowledged type
- **WHEN** a type and its fields are acknowledged, and a later session adds a new field to that type
- **THEN** the new field SHALL be listed on its own line
- Source: `tests/test_format_canary.py::test_new_field_on_acked_type_is_reported` (written in this change)

#### Scenario: Unknown name
- **WHEN** `--ack` names one listed value and one value that isn't listed
- **THEN** the command SHALL exit 1 naming the second, and both SHALL still be listed
- Source: `tests/test_format_canary.py::test_ack_unlisted_value_acks_nothing` (written in this change)

#### Scenario: Ack without the tables
- **WHEN** `--ack` runs against a database with sessions but without the observation tables
- **THEN** it SHALL exit 1 with the no-observations message and leave the schema unchanged
- Source: `tests/test_format_canary.py::test_ack_never_migrates` (written in this change)

### Requirement: Drift is caught end to end
A transcript-format change SHALL travel the whole path: recorded by an index pass or the SessionEnd hook's re-index, listed by `sessions doctor format`, and, once acknowledged, not reported again, even when a newer Claude Code version records it. The SessionEnd hook SHALL print nothing about it.

#### Scenario: Roadmap acceptance
- **WHEN** the drift fixture is indexed, then `sessions doctor format` runs, then `SessionEnd` fires for it, then `--ack` runs, then `SessionEnd` fires for a newer-version copy of the fixture
- **THEN** the report SHALL name the unknown type and field, the second `SessionEnd` SHALL record the newer version's observations, the report SHALL afterwards show no drift, and neither `SessionEnd` SHALL print anything
- Source: `tests/test_format_canary.py::test_drift_fixture_end_to_end` (written in this change)

### Requirement: Subagent transcripts are observed
Each parse of an indexed subagent transcript (subagent-transcripts) SHALL record its format values as a session's parse does, with the child as the sample. A child sample SHALL be shown as its session's short id and its agent id, with a hint to run `sessions agents` on that session. The known list SHALL include the values the subagent transcripts on this machine held when this change was made, so that only later values are reported. The coverage line SHALL keep counting sessions only.

#### Scenario: Child values recorded
- **WHEN** a child transcript holds an entry type no session transcript holds
- **THEN** `sessions doctor format` SHALL list it, with the sample shown as `<session prefix>/<agent id>`
- Source: `tests/test_format_canary.py::test_child_values_recorded` (written in this change)
