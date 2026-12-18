## MODIFIED Requirements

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
- **WHEN** an unchanged session with compaction summaries is indexed twice and then force re-parsed
- **THEN** no compaction-summary topic SHALL be recorded twice
- Source: `tests/test_hook_topics_survive_reindex.py::test_compaction_summary_topics_are_added_not_duplicated_on_reindex`
