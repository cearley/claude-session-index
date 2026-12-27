# transcript-text-cleaning Specification

## Purpose

Defines how user entries in a transcript are classified and cleaned of harness noise, how a session's title is chosen, and how real user turns are counted, so that indexing, search and topics agree on what the user actually said.

## Requirements

### Requirement: Text extracted from message content
The system SHALL read a message's text from either a plain string or a list of content blocks, joining the text blocks with a space and ignoring every other block type. Any other content value SHALL yield empty text.

#### Scenario: Plain string
- **WHEN** a message's content is the string `hello`
- **THEN** its text SHALL be `hello`
- Source: `tests/test_text.py::test_extract_text_from_content_handles_plain_string`

#### Scenario: Several text blocks
- **WHEN** a message's content is two text blocks `a` and `b`
- **THEN** its text SHALL be `a b`
- Source: `tests/test_text.py::test_extract_text_from_content_joins_text_blocks`

#### Scenario: Non-text blocks ignored
- **WHEN** a message's content mixes a tool result block and a text block
- **THEN** only the text block's text SHALL be returned
- Source: `tests/test_text.py::test_extract_text_from_content_ignores_non_text_blocks`

#### Scenario: Unsupported content
- **WHEN** a message's content is missing or a number
- **THEN** its text SHALL be empty
- Source: `tests/test_text.py::test_extract_text_from_content_empty_for_other_types`

### Requirement: User entries classified by kind
The system SHALL classify every user transcript entry as exactly one of: compaction summary, tool-result-only, interrupt, slash command, skill body, system noise, or real user text, checking in that order (an entry with no text is system noise). The indexer and the event log SHALL use this one classification.

#### Scenario: Slash command
- **WHEN** a user entry carries `<command-name>/example-cmd</command-name>` and `<command-args>foo bar</command-args>`
- **THEN** it SHALL be a slash command named `/example-cmd` with arguments `foo bar` and text `/example-cmd foo bar`
- Source: `tests/test_text.py::test_noise_session_slash_command_entry_classified`

#### Scenario: Harness caveat only
- **WHEN** a user entry holds only a local-command caveat and its output
- **THEN** it SHALL be system noise with empty text
- Source: `tests/test_text.py::test_noise_session_caveat_only_entry_is_system_noise`

#### Scenario: Injected skill body
- **WHEN** a user entry's text starts with `Base directory for this skill:`
- **THEN** it SHALL be a skill body with empty text
- Source: `tests/test_text.py::test_noise_session_skill_body_entry_is_skill_body`, `tests/test_text.py::test_is_skill_body_detects_injected_prefix`

#### Scenario: Interrupt marker
- **WHEN** a user entry's text starts with `[Request interrupted by user`
- **THEN** it SHALL be an interrupt with empty text
- Source: `tests/test_text.py::test_noise_session_interrupt_entry_is_interrupt`, `tests/test_text.py::test_is_interrupt_detects_marker`

#### Scenario: Compaction summary
- **WHEN** a user entry is flagged `isCompactSummary`
- **THEN** it SHALL be a compaction summary carrying the summary text
- Source: `tests/test_text.py::test_compaction_session_summary_entry_classified`

#### Scenario: Tool results only
- **WHEN** a user entry's content is one or more tool result blocks and nothing else
- **THEN** it SHALL be tool-result-only
- Source: `tests/test_text.py::test_basic_session_tool_result_only_entries_classified`, `tests/test_text.py::test_is_tool_result_only_false_for_text_or_string`

#### Scenario: Real text
- **WHEN** a user entry has text left after noise stripping and matches none of the other kinds
- **THEN** it SHALL be real user text carrying the cleaned text
- Source: `tests/test_text.py::test_noise_session_final_real_message_survives`

### Requirement: Harness wrappers stripped from user text
The system SHALL remove `<system-reminder>`, `<local-command-caveat>`, `<local-command-stdout>`, `<local-command-stderr>` and `<task-notification>` blocks, and `<command-message>…</command-message>` blocks, tags and contents both, from user text, and SHALL leave everything else untouched.

#### Scenario: Reminder before a real message
- **WHEN** a user entry is a system reminder followed by `Actually, can you check the error logs for yesterday?`
- **THEN** the entry SHALL be real user text and its cleaned text SHALL be just that question
- Source: `tests/test_text.py::test_strip_wrappers_removes_system_reminder_keeps_real_text`, `tests/test_text.py::test_noise_session_system_reminder_with_real_tail_is_real`

#### Scenario: Wrapper-only text
- **WHEN** a user entry contains only a local-command caveat and stdout block
- **THEN** stripping SHALL leave empty text
- Source: `tests/test_text.py::test_strip_wrappers_removes_local_command_caveat_and_stdout`

#### Scenario: Clean text unchanged
- **WHEN** user text contains no wrapper tags
- **THEN** it SHALL be returned unchanged
- Source: `tests/test_text.py::test_strip_wrappers_noop_on_clean_text`

### Requirement: Only real text and slash commands count as user prompts
The system SHALL treat real user text and slash commands as what the user said, and SHALL drop every other kind. Only prompts longer than 10 characters SHALL be kept for search and title selection.

#### Scenario: Cleaned text per kind
- **WHEN** cleaned user text is requested for a caveat-only, skill-body or interrupt entry
- **THEN** there SHALL be none; for a slash command or real entry it SHALL be that entry's text
- Source: `tests/test_text.py::test_clean_user_text_returns_none_for_noise_kinds`, `tests/test_text.py::test_clean_user_text_returns_text_for_real_and_slash_command`

#### Scenario: Noise kept out of a session's prompts
- **WHEN** a transcript mixes reminders, caveats, slash-command wrappers, skill bodies and interrupts with real messages
- **THEN** the session's prompts SHALL contain the real messages and none of the wrapper text, skill-body prefix or interrupt marker
- Source: `tests/test_noise_filtering.py::test_noise_session_user_prompts_exclude_harness_noise`, `tests/test_noise_filtering.py::test_noise_session_user_prompts_include_real_messages`

#### Scenario: Short prompt
- **WHEN** a real user turn is 10 characters or fewer
- **THEN** it SHALL still count as a turn but SHALL NOT be kept as a prompt
- Source: (untested) `session_index/parsing.py` `scan_transcript`

### Requirement: Custom title takes precedence
When a transcript has custom-title entries, the system SHALL use the latest one as the session's display title. A custom title in the `>>> NAME ...... [tags]` form SHALL also give the session `NAME` as its title and the bracketed text as its tags, while the display title keeps the raw text.

#### Scenario: Convention title with tags
- **WHEN** the custom title is `>>> Demo Session ...... [infra, tooling]`
- **THEN** the title SHALL be `Demo Session`, the display title SHALL be the raw text, and the tags SHALL be `infra, tooling`
- Source: `tests/test_baseline_parsing.py::test_custom_title_parses_name_and_tags`

#### Scenario: Several custom titles
- **WHEN** a transcript has more than one custom-title entry
- **THEN** the last one SHALL be the display title
- Source: (untested) `session_index/parsing.py` `scan_transcript`

### Requirement: Compaction summary title fallback
With no custom title, the system SHALL use the first compaction summary in the transcript as the title, cut to 77 characters plus `...` when longer than 80, ahead of any user prompt.

#### Scenario: Summary flagged on a user entry
- **WHEN** a transcript has no custom title and a user entry flagged as a compaction summary
- **THEN** the display title SHALL be that summary's text
- Source: `tests/test_parsing.py::test_scan_transcript_derives_title_from_summary_when_no_custom_title`

#### Scenario: Legacy summary entry
- **WHEN** a transcript has no custom title and a legacy `summary` entry
- **THEN** the display title SHALL be that summary
- Source: `tests/test_baseline_parsing.py::test_legacy_summary_sets_has_compaction_and_title`

#### Scenario: Summary beats a real first prompt
- **WHEN** a continued session's compaction summary begins `This session is being continued`
- **THEN** the display title SHALL begin with that text
- Source: `tests/test_session_lookup.py::test_session_header_returns_title_start_and_project`

### Requirement: Prompt-derived title fallback
With no custom title and no compaction summary, the system SHALL use the first line of the first of the session's first five prompts whose first line is longer than 10 characters and doesn't start with `#`, `You are`, `Caveat:` or `Explore the`, cut to 77 characters plus `...` when longer than 80. If no prompt qualifies, the session SHALL have no title.

#### Scenario: Noise-like prompts skipped
- **WHEN** the prompts are `# Curation Data`, `You are a helpful agent`, `Please fix the login bug end to end.`
- **THEN** the title SHALL be `Please fix the login bug end to end.`
- Source: `tests/test_parsing.py::test_pick_title_from_prompts_skips_system_noise`

#### Scenario: No qualifying prompt
- **WHEN** every prompt starts with a skipped prefix
- **THEN** there SHALL be no title
- Source: `tests/test_parsing.py::test_pick_title_from_prompts_returns_none_when_all_prompts_are_noise`

#### Scenario: Slash command as title
- **WHEN** the first qualifying prompt is a slash command
- **THEN** the title SHALL be the command and its arguments, not the raw wrapper text
- Source: `tests/test_noise_filtering.py::test_noise_session_title_is_the_slash_command_not_raw_wrapper_text`

### Requirement: Exchange count is real turns, message count is raw entries
The system SHALL report a session's exchange count as its number of real-text and slash-command user entries, and its message count as its total number of user and assistant entries, noise and tool results included (field meanings in `docs/DOMAIN.md`).

#### Scenario: Noise entries don't count as turns
- **WHEN** a transcript has 6 user entries of which 2 are real text and 1 is a slash command, and 11 user and assistant entries in total
- **THEN** the exchange count SHALL be 3 and the message count 11
- Source: `tests/test_model_accuracy.py::test_exchange_count_means_real_user_turns_not_raw_entries`, `tests/test_model_accuracy.py::test_message_count_keeps_the_old_raw_entry_count`, `tests/test_noise_filtering.py::test_noise_session_exchange_count_means_real_turns_not_raw_entries`

#### Scenario: Tool results don't count as turns
- **WHEN** a transcript has 1 real prompt and 2 tool-result-only user entries among 6 entries
- **THEN** the exchange count SHALL be 1 and the message count 6
- Source: `tests/test_baseline_parsing.py::test_basic_session_counts_exchanges_and_tools`

#### Scenario: Streamed assistant chunks
- **WHEN** a transcript has 2 real user turns and 4 raw assistant entries from streamed replies
- **THEN** the exchange count SHALL be 2 and the message count 6, each streamed chunk counted
- Source: `tests/test_model_accuracy.py::test_streamed_duplicate_session_exchange_vs_message_count`
