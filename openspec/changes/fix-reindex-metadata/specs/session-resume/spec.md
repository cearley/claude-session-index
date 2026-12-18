## MODIFIED Requirements

### Requirement: Resume card shows the last compaction summary
The system SHALL show the session's latest compaction-summary topic, when it has any, as `Last compaction summary: <text>`, where the text is that topic (the summary cut to 120 characters). With several, it SHALL show the latest: the most recently captured, and among summaries captured together (one parse), the one that comes last in the transcript.

#### Scenario: Compacted session
- **WHEN** a session was compacted
- **THEN** its card SHALL include `Last compaction summary:` followed by the summary text, cut to 120 characters
- Source: `tests/test_resume.py::test_latest_compaction_summary_is_found`, `tests/test_cli_characterization.py::test_resume_by_project`

#### Scenario: Never compacted
- **WHEN** a session was never compacted
- **THEN** no compaction summary line SHALL be shown
- Source: `tests/test_resume.py::test_latest_compaction_summary_is_none_without_compaction`

#### Scenario: Several summaries from one parse
- **WHEN** a session's transcript holds two compaction summaries and it is indexed once
- **THEN** the card SHALL show the second one
- Source: `tests/test_reindex_metadata.py::test_latest_compaction_summary_is_the_last_in_the_transcript`
