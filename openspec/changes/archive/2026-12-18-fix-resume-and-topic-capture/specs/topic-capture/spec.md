## MODIFIED Requirements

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
