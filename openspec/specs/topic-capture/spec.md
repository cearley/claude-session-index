# topic-capture Specification

## Purpose

Defines the `session-topic-capture` Claude Code hook handler, which records point-in-time topics during a live session (periodically, around compaction and at session end) and keeps them through re-indexing.

## Requirements

### Requirement: One hook handler serves four events
`session-topic-capture` SHALL handle the `UserPromptSubmit`, `PreCompact`, `PostCompact` and `SessionEnd` hook events, taking the event name from its first argument (else `CLAUDE_HOOK_EVENT_NAME`) and the session ID from the hook's stdin JSON (else `CLAUDE_SESSION_ID`). It SHALL do nothing when the session ID is unknown or the event is not one of the four. It makes no API calls.

#### Scenario: Shipped hook configuration
- **WHEN** the user installs `hooks/settings-snippet.json`
- **THEN** each of the four events SHALL run `session-topic-capture <EventName>` with an empty matcher
- Source: (untested): `hooks/settings-snippet.json`

#### Scenario: No session ID
- **WHEN** neither stdin JSON nor `CLAUDE_SESSION_ID` gives a session ID
- **THEN** the handler SHALL exit without writing anything
- Source: (untested): `session_index/topic_capture.py` `main`, `get_session_id`

#### Scenario: Unrecognized event
- **WHEN** the handler is called with any other event name
- **THEN** it SHALL do nothing
- Source: (untested): `session_index/topic_capture.py` `main`

### Requirement: Topics are captured periodically during a session
On `UserPromptSubmit`, the system SHALL capture a topic once the transcript has at least 10 real user turns and at least 10 more than at its last capture, recording it with source `hook_periodic` and the turn count as its exchange number. Real turns are real prompts and slash commands per `text.classify_user_entry`, the count the indexer stores as `exchange_count`. Each session's last capture point SHALL be kept, with an update time, in `~/.session-index/topic-capture-state.json`.

#### Scenario: Below the first interval
- **WHEN** the transcript has fewer than 10 real user turns, however many tool-result entries it has
- **THEN** no topic SHALL be captured
- Source: `tests/test_resume_and_topic_capture.py::test_periodic_capture_waits_for_ten_real_turns`

#### Scenario: Interval reached
- **WHEN** the transcript has 10 more real user turns than at the last capture and a usable recent message exists
- **THEN** a topic SHALL be written to the status-line file and the session's topic timeline with exchange number equal to the turn count, and the state file SHALL record the new capture point
- Source: `tests/test_resume_and_topic_capture.py::test_periodic_capture_at_ten_real_turns`

#### Scenario: Next interval
- **WHEN** a topic was captured at 10 turns and the transcript now has 15
- **THEN** no new topic SHALL be captured until it reaches 20
- Source: `tests/test_resume_and_topic_capture.py::test_periodic_capture_waits_for_the_next_interval`

#### Scenario: Capture point from the old count
- **WHEN** the state file holds a capture point larger than the session's current real-turn count (written when captures counted raw user lines)
- **THEN** it SHALL be treated as 0, so capture resumes at the next interval
- Source: `tests/test_resume_and_topic_capture.py::test_capture_point_from_the_old_count_is_reset`

#### Scenario: Transcript not found
- **WHEN** no configured projects directory contains the session's transcript
- **THEN** nothing SHALL be captured
- Source: `tests/test_resume_and_topic_capture.py::test_periodic_capture_without_transcript_does_nothing`

### Requirement: PreCompact captures the last real prompt
On `PreCompact`, the system SHALL always try to capture a topic from the most recent usable user messages, recording it with source `hook_precompact`, and SHALL never take it from an earlier compaction's summary.

#### Scenario: Session that was already compacted once
- **WHEN** `PreCompact` fires on a session whose transcript contains an earlier compaction summary
- **THEN** the topic SHALL come from a real prompt, not from "This session is being continued…", and SHALL be written to both the status-line file and the timeline
- Source: `tests/test_topic_capture_cleanup.py::test_pre_compact_still_uses_last_real_prompt`

### Requirement: PostCompact captures the compaction summary's intent
On `PostCompact`, the system SHALL build a topic from the payload's `compact_summary`, using its "Primary Request and Intent" section when present and the whole summary otherwise, and SHALL record it with source `hook_postcompact` alongside, not instead of, the PreCompact topic. It SHALL write nothing when the summary is missing or empty.

#### Scenario: Summary with numbered sections
- **WHEN** the summary's section 1 reads "Primary Request and Intent: The user asked to rename the gizmo registry. …"
- **THEN** the topic SHALL be `The user asked to rename the gizmo registry`
- Source: `tests/test_topic_capture_cleanup.py::test_post_compact_stores_summary_as_hook_postcompact`

#### Scenario: Summary without section headings
- **WHEN** the summary is `<summary>Fixed the flaky sprocket test. Then tidied up.</summary>`
- **THEN** the topic SHALL be `Fixed the flaky sprocket test`
- Source: `tests/test_topic_capture_cleanup.py::test_post_compact_without_section_headings_uses_first_sentence`

#### Scenario: Unusable summary
- **WHEN** `compact_summary` is absent, empty, null or an empty `<summary>` block
- **THEN** no topic file or timeline row SHALL be written
- Source: `tests/test_topic_capture_cleanup.py::test_post_compact_without_usable_summary_writes_nothing`

#### Scenario: Both compaction topics kept
- **WHEN** `PreCompact` and then `PostCompact` fire for one session
- **THEN** the timeline SHALL hold a `hook_precompact` row followed by a different `hook_postcompact` row
- Source: `tests/test_topic_capture_cleanup.py::test_precompact_and_postcompact_rows_coexist`

### Requirement: SessionEnd records a final topic and cleans up
On `SessionEnd`, the system SHALL first delete that session's status-line topic file (leaving other sessions' files alone) and drop the session from the state file, then, if the transcript is found, record a final topic in the timeline only with source `hook_session_end` and re-index that session's transcript. It SHALL also prune what sessions that never reached `SessionEnd` left behind: state entries not updated for 7 days and topic files not modified for 7 days.

#### Scenario: Topic file removed
- **WHEN** `SessionEnd` fires and topic files exist for this and another session
- **THEN** only this session's file SHALL be deleted
- Source: `tests/test_topic_capture_cleanup.py::test_session_end_removes_only_that_sessions_topic_file`

#### Scenario: Transcript gone
- **WHEN** `SessionEnd` fires for a session whose transcript can't be found
- **THEN** its topic file SHALL still be deleted and its state entry SHALL still be removed
- Source: `tests/test_topic_capture_cleanup.py::test_session_end_removes_topic_file_even_without_transcript`, `tests/test_resume_and_topic_capture.py::test_session_end_without_transcript_clears_state`

#### Scenario: No topic file
- **WHEN** `SessionEnd` fires for a session that never had a topic file
- **THEN** nothing SHALL fail and the topics directory SHALL be unchanged
- Source: `tests/test_topic_capture_cleanup.py::test_session_end_without_topic_file_is_a_no_op`

#### Scenario: Final topic goes to the timeline only
- **WHEN** `SessionEnd` fires for a session with a usable recent message
- **THEN** one `hook_session_end` timeline row SHALL be written and no topic file SHALL be recreated
- Source: `tests/test_topic_capture_cleanup.py::test_session_end_still_records_final_topic_in_db`

#### Scenario: Re-index and state cleanup
- **WHEN** `SessionEnd` fires and the transcript is found
- **THEN** that one transcript SHALL be re-indexed and the session's entry SHALL be removed from the state file
- Source: `tests/test_resume_and_topic_capture.py::test_session_end_reindexes_and_clears_state`

#### Scenario: Leftovers from crashed sessions
- **WHEN** `SessionEnd` fires and the state file and topics directory also hold entries for other sessions, some last updated more than 7 days ago and some recently
- **THEN** the stale state entries and topic files SHALL be removed and the recent ones kept
- Source: `tests/test_resume_and_topic_capture.py::test_session_end_prunes_stale_leftovers`

#### Scenario: Pruning never blocks SessionEnd
- **WHEN** pruning fails (for example the topics directory can't be read, or another hook process removes a file mid-scan)
- **THEN** the system SHALL skip that file or the prune, and still record the final topic and re-index the session
- Source: `tests/test_resume_and_topic_capture.py::test_prune_failure_does_not_abort_session_end`, `tests/test_resume_and_topic_capture.py::test_prune_skips_a_file_that_vanishes`

#### Scenario: Long-idle live session
- **WHEN** a session stays open but idle for more than 7 days and another session ends
- **THEN** its topic file and state entry MAY be pruned; its next qualifying prompt recaptures a topic. Topics directories are assumed to hold only topic files
- Source: (by design) `session_index/topic_capture.py` `prune_stale`

#### Scenario: State entry without a timestamp
- **WHEN** the state file holds an entry written before entries carried an update time
- **THEN** pruning SHALL stamp it with the current time instead of removing it
- Source: `tests/test_resume_and_topic_capture.py::test_prune_stamps_legacy_state_entries`

### Requirement: Topic candidates are real recent user messages
The system SHALL pick topic candidates from the last 200 KB of the transcript, newest first, classifying user entries with `text.classify_user_entry`: a real prompt's cleaned text is a candidate, a slash command contributes only its arguments, and every other kind is skipped. Candidates under 15 characters, filler replies such as "ok" and a few fixed harness phrases SHALL be dropped. At most 3 candidates SHALL be considered for UserPromptSubmit and 5 otherwise.

#### Scenario: Wrapped message keeps its real text
- **WHEN** a user message is a `<system-reminder>` block followed by real text
- **THEN** the real text SHALL be a candidate, without the wrapper
- Source: `tests/test_topic_capture_text.py::test_system_reminder_wrapped_message_still_yields_real_text`

#### Scenario: Noise entries skipped
- **WHEN** the transcript holds a caveat-only message, an "ok", a skill body and an interrupt marker
- **THEN** none of them SHALL be a candidate, while the real final message SHALL be
- Source: `tests/test_topic_capture_text.py::test_caveat_only_message_is_skipped_entirely`, `tests/test_topic_capture_text.py::test_skill_body_message_is_skipped`, `tests/test_topic_capture_text.py::test_interrupt_message_is_skipped`, `tests/test_topic_capture_text.py::test_real_final_message_is_included`

#### Scenario: Compaction summaries and tool results skipped
- **WHEN** the transcript holds a compaction summary entry and tool-result-only entries
- **THEN** neither SHALL be a candidate
- Source: `tests/test_topic_capture_text.py::test_compaction_summary_entry_is_not_treated_as_a_recent_message`, `tests/test_topic_capture_text.py::test_tool_result_only_entries_excluded`

#### Scenario: Slash command arguments
- **WHEN** the latest user entry is `/ralph implement the login page redesign` and an earlier one is a bare `/clear`
- **THEN** `implement the login page redesign` SHALL be a candidate, `/clear` SHALL NOT, and no candidate SHALL contain `<command-name>`
- Source: `tests/test_resume_and_topic_capture.py::test_slash_command_contributes_its_arguments`

#### Scenario: Fixed harness phrases skipped
- **WHEN** a recent user message is a bare `/`, or starts with "This session has ended", "Please curate the memories" or "implement the following plan"
- **THEN** it SHALL NOT be a topic candidate
- Source: (untested) `session_index/topic_capture.py` `SKIP_PATTERNS`

#### Scenario: Candidate caps
- **WHEN** the handler runs for UserPromptSubmit, or for PreCompact or SessionEnd
- **THEN** it SHALL consider at most 3, or at most 5, recent candidates respectively
- Source: (untested) `session_index/topic_capture.py` `handle_user_prompt_submit`, `handle_pre_compact`, `handle_session_end`

### Requirement: Topic text is a short first sentence
The system SHALL make a topic from the newest candidate by removing code blocks, inline code, link targets and markdown markers, taking the first sentence, cutting to the first clause if that is over 60 characters, truncating to 57 characters plus `...` if still too long, and capitalizing the first letter. If the cleaned message, checked before the sentence split, is under 10 characters it SHALL fall back to the next-newest candidate.

#### Scenario: First sentence only
- **WHEN** the candidate is "Fixed the flaky sprocket test. Then tidied up."
- **THEN** the topic SHALL be `Fixed the flaky sprocket test`
- Source: `tests/test_topic_capture_cleanup.py::test_post_compact_without_section_headings_uses_first_sentence`

#### Scenario: Long sentence
- **WHEN** the first sentence is over 60 characters with no shorter clause
- **THEN** the topic SHALL be its first 57 characters followed by `...`
- Source: (untested): `session_index/topic_capture.py` `extract_topic`

#### Scenario: Too short after cleaning
- **WHEN** the newest candidate is mostly code and leaves under 10 characters
- **THEN** the topic SHALL come from the next-newest candidate, or there SHALL be none
- Source: (untested): `session_index/topic_capture.py` `extract_topic`

#### Scenario: Short first sentence in a long message
- **WHEN** the candidate is "Hi. Then a long explanation of the bug follows here."
- **THEN** the topic SHALL be `Hi`, because the length check runs on the whole cleaned message, not on the first sentence
- Source: (untested) `session_index/topic_capture.py:201-205`

### Requirement: Hook topics survive re-indexing
The system SHALL keep hook-captured topic rows through every re-index, including forced re-parses and backfills, since the indexer can't rebuild them from the transcript. A missing database SHALL NOT make the hook fail.

#### Scenario: Forced re-index
- **WHEN** a session with a `hook_periodic` topic is re-indexed
- **THEN** the topic row SHALL remain with the same text and capture time
- Source: `tests/test_hook_topics_survive_reindex.py::test_hook_periodic_topic_survives_forced_reindex`, `tests/test_hook_topics_survive_reindex.py::test_forced_reindex_replaces_session_events_but_keeps_hook_topics`

#### Scenario: Backfill
- **WHEN** a backfill skips an unchanged session with a `hook_session_end` topic
- **THEN** that topic SHALL remain
- Source: `tests/test_hook_topics_survive_reindex.py::test_hook_session_end_topic_survives_backfill_rescan`

#### Scenario: No database yet
- **WHEN** the hook fires before the database has been created
- **THEN** the topic file SHALL still be written and the timeline write skipped with a message on stderr
- Source: (untested): `session_index/topic_capture.py` `write_topic_db`

### Requirement: Unusable hook input never fails the user's turn
The hook SHALL exit 0, with no output, when its stdin payload isn't a JSON object: not JSON at all, empty, or valid JSON of another type. Fields of the wrong type SHALL be ignored, as though they were missing. A state file that can't be read, isn't valid JSON, or holds valid JSON that isn't an object SHALL be treated as empty. Interrupts (`KeyboardInterrupt`, `SystemExit`) raised while the hook reads its input SHALL still propagate.

#### Scenario: Malformed payload
- **WHEN** the hook runs, for any event, with a stdin payload that is not JSON, is empty, is a JSON array, number, string or `null`, or carries a `session_id` that isn't a string
- **THEN** it SHALL exit 0 with nothing on stderr and SHALL not create the database
- Source: `tests/test_topic_capture_errors.py::test_hook_exits_zero_on_malformed_payload`

#### Scenario: Corrupt or unreadable state file
- **WHEN** the state file isn't valid JSON, or reading it raises an `OSError`
- **THEN** the hook SHALL treat the state as empty
- Source: `tests/test_topic_capture_errors.py::test_corrupt_state_file_reads_as_empty`, `tests/test_topic_capture_errors.py::test_unreadable_state_file_reads_as_empty`

#### Scenario: State file that isn't a JSON object
- **WHEN** the state file holds valid JSON that isn't an object, such as `[]`, or checking whether it exists raises an `OSError`
- **THEN** the hook SHALL treat the state as empty
- Source: `tests/test_topic_capture_errors.py::test_non_object_state_file_reads_as_empty` (written in this change)

#### Scenario: Interrupt while reading state
- **WHEN** reading the state file raises `KeyboardInterrupt` or `SystemExit`
- **THEN** that exception SHALL propagate
- Source: `tests/test_topic_capture_errors.py::test_state_read_does_not_swallow_interrupts`
