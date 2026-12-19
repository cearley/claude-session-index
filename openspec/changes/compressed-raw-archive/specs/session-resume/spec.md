# Spec Delta

## MODIFIED Requirements

### Requirement: Resume card shows where the session left off
The system SHALL print, for each session, a card with its title, start time, environment label and active minutes, the session's last three cleaned user prompts in chronological order (each cut to 200 characters), and Claude's last non-empty reply (cut to 400 characters), read from the session's transcript, or from its archive copy when the transcript is gone. Which prompts count as "cleaned" is defined by transcript-text-cleaning.

#### Scenario: Last prompts and reply
- **WHEN** a session's transcript has the prompts "Let's refactor the auth module." and "Great, now also add rate limiting." and Claude's last reply "Added rate limiting to the login endpoint."
- **THEN** the card SHALL show both prompts in that order and that reply
- Source: `tests/test_resume.py::test_last_messages_returns_cleaned_user_prompts_in_chronological_order`, `tests/test_resume.py::test_last_messages_returns_claudes_last_reply`, `tests/test_cli_characterization.py::test_resume_by_project`

#### Scenario: Only the most recent prompts
- **WHEN** a session has more prompts than are asked for
- **THEN** only the most recent ones SHALL be shown
- Source: `tests/test_resume.py::test_last_messages_limits_to_n_most_recent_prompts`

#### Scenario: Transcript file missing
- **WHEN** the session's transcript file no longer exists and has no archive copy
- **THEN** the card SHALL show no prompts and no reply, and still show the rest
- Source: `tests/test_resume.py::test_last_messages_on_missing_file_returns_empty`

#### Scenario: Transcript file missing but archived
- **WHEN** the session's transcript file no longer exists but has an archive copy
- **THEN** the card SHALL show the same prompts and reply as it did from the transcript
- Source: `tests/test_archive_reads.py::test_resume_card_reads_the_archive_copy` (written in this change)

#### Scenario: Card header
- **WHEN** a session card is printed
- **THEN** its first lines SHALL be `╭─── <title>` and a metadata line of start time (to the minute), `env:<name>` and `<N>min active`
- Source: `tests/test_cli_characterization.py::test_resume_by_project` (title line); metadata line (untested) `session_index/resume.py` `format_resume_meta`
