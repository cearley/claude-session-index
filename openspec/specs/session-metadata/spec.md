# session-metadata Specification

## Purpose

Defines the per-session facts derived from a transcript beyond its text: tools, agents, skills and slash commands, compaction, model usage, project identity (working directory, branch, version), machine, tags and client.

## Requirements

### Requirement: Tool usage counted per tool
The system SHALL count, per session, how many times each tool was called, from the tool-use blocks in Claude's replies (table shape in `docs/DOMAIN.md`, Tool).

#### Scenario: Tools in a basic session
- **WHEN** a session's replies call `Read` once and `Bash` once
- **THEN** the session's tool usage SHALL be `Read: 1`, `Bash: 1`
- Source: `tests/test_baseline_parsing.py::test_basic_session_counts_exchanges_and_tools`

#### Scenario: Agent and Skill calls are tools too
- **WHEN** a reply calls `Read`, `Agent` and `Skill`
- **THEN** each SHALL appear once in tool usage, in addition to the agent and skill tracking below
- Source: `tests/test_parsing.py::test_scan_transcript_extracts_tool_agent_and_skill_usage`

### Requirement: Subagent dispatches tracked by agent type
The system SHALL record each `Agent` or `Task` tool call under its `subagent_type`, or under `general-purpose` when none is given, and count calls per agent type.

#### Scenario: Named subagent
- **WHEN** a session dispatches one `code-reviewer` subagent
- **THEN** its agents SHALL be `code-reviewer: 1`
- Source: `tests/test_agents_skills_compaction.py::test_agent_tool_use_recorded_with_subagent_type`

#### Scenario: No subagent type
- **WHEN** an `Agent` call has no `subagent_type`
- **THEN** it SHALL be recorded as `general-purpose`
- Source: `tests/test_agents_skills_compaction.py::test_missing_subagent_type_defaults_to_general_purpose`

### Requirement: Skills and slash commands tracked by source
The system SHALL record a `Skill` tool call under its skill name with source `tool`, and a slash command typed by the user under its command name (leading `/` kept) with source `slash`, counting uses per name and source.

#### Scenario: Skill tool call
- **WHEN** Claude calls the `Skill` tool with skill `save-session`
- **THEN** the session's skills SHALL include `save-session` from source `tool`, used once
- Source: `tests/test_agents_skills_compaction.py::test_skill_tool_recorded_in_skills_with_source_tool`

#### Scenario: Slash command
- **WHEN** the user runs `/example-cmd`
- **THEN** the session's skills SHALL include `/example-cmd` from source `slash`, used once
- Source: `tests/test_agents_skills_compaction.py::test_slash_command_recorded_in_skills_with_source_slash`

#### Scenario: Skill call without a name
- **WHEN** a `Skill` call has no skill name in its input
- **THEN** it SHALL count as a tool call but SHALL NOT be recorded as a skill
- Source: (untested) `session_index/parsing.py` `_extract_tool_usage`

### Requirement: Tags from the title convention or from skills used
The system SHALL take a session's tags from its `>>> NAME ...... [tags]` custom title when present. Otherwise it SHALL derive tags from the skill and slash-command names used, leading `/` removed, deduplicated, sorted and comma-joined, and SHALL leave tags empty when neither applies.

#### Scenario: Derived from skills
- **WHEN** a session without convention tags uses the `save-session` skill
- **THEN** its tags SHALL include `save-session`
- Source: `tests/test_machine_and_tags.py::test_tags_auto_derived_from_skills_and_slash_commands_when_no_explicit_tags`, `tests/test_parsing.py::test_scan_transcript_auto_derives_tags_from_skills_used`

#### Scenario: Explicit tags win
- **WHEN** the custom title sets tags `infra, tooling`
- **THEN** the tags SHALL be exactly `infra, tooling`
- Source: `tests/test_machine_and_tags.py::test_explicit_title_tags_are_not_overridden_by_auto_derivation`

#### Scenario: No tags
- **WHEN** a session has no convention tags and used no skills or slash commands
- **THEN** it SHALL have no tags
- Source: `tests/test_machine_and_tags.py::test_no_tags_when_neither_explicit_nor_any_skills_used`

### Requirement: Compaction detected and counted
The system SHALL mark a session as compacted and count one compaction for each `compact_boundary` system entry and each legacy `summary` entry, and SHALL keep each compaction summary's text for search and topics.

#### Scenario: Current compaction marker
- **WHEN** a transcript has one `compact_boundary` entry
- **THEN** the session SHALL be compacted with a count of 1, and its summary text SHALL be kept
- Source: `tests/test_agents_skills_compaction.py::test_compact_boundary_sets_has_compaction_and_count`, `tests/test_agents_skills_compaction.py::test_compact_boundary_summary_text_is_captured`, `tests/test_parsing.py::test_scan_transcript_detects_compact_boundary_compaction`

#### Scenario: Legacy summary marker
- **WHEN** a transcript has one legacy `summary` entry
- **THEN** the session SHALL be compacted with a count of 1
- Source: `tests/test_agents_skills_compaction.py::test_legacy_summary_format_still_detected`

#### Scenario: No compaction
- **WHEN** a transcript has neither marker
- **THEN** the session SHALL NOT be compacted and its count SHALL be 0
- Source: `tests/test_agents_skills_compaction.py::test_session_without_compaction_has_zero_count`

### Requirement: Session model and per-model usage
The system SHALL report a session's model as the most-used non-synthetic model by message count (a model whose name starts with `<` is synthetic), falling back to the most-used model when all are synthetic. It SHALL also report each model's message and token counts, counting a streamed reply's repeated chunks once by message id.

#### Scenario: Synthetic model ignored
- **WHEN** a session has replies from `<synthetic>` and `claude-sonnet-5-20261001`
- **THEN** the session's model SHALL be `claude-sonnet-5-20261001`, even if `<synthetic>` has more messages
- Source: `tests/test_model_accuracy.py::test_model_skips_synthetic_in_favor_of_the_real_model`, `tests/test_parsing.py::test_resolve_model_prefers_non_synthetic_model_by_message_count`

#### Scenario: Only synthetic replies
- **WHEN** every reply is from `<synthetic>`
- **THEN** the session's model SHALL be `<synthetic>`
- Source: `tests/test_parsing.py::test_resolve_model_falls_back_to_synthetic_when_nothing_real_seen`

#### Scenario: Per-model breakdown kept for every model
- **WHEN** a session with synthetic and real replies is indexed
- **THEN** both models SHALL appear in its per-model usage with their own message counts
- Source: `tests/test_model_accuracy.py::test_indexing_writes_session_models_and_message_count`, `tests/test_model_accuracy.py::test_session_models_breakdown_has_one_row_per_real_model`

#### Scenario: Streamed chunks counted once
- **WHEN** one reply arrives as 3 chunks sharing a message id, plus one other reply
- **THEN** that model SHALL show 2 messages and each reply's tokens SHALL be counted once
- Source: `tests/test_model_accuracy.py::test_session_models_dedupes_streamed_duplicates_by_message_id`, `tests/test_parsing.py::test_scan_transcript_dedupes_streamed_model_usage_by_message_id`

### Requirement: Working directory, branch, version and entrypoint
The system SHALL report a session's working directory, Claude Code version and entrypoint as the most common value across its entries, and its git branch as the last one seen.

#### Scenario: Stable values
- **WHEN** every entry has the same cwd, branch, version and entrypoint
- **THEN** the session SHALL report those values
- Source: `tests/test_project_entity.py::test_stable_cwd_branch_version_entrypoint_are_captured`, `tests/test_project_entity.py::test_session_row_carries_project_id_fk`

#### Scenario: Values change mid-session
- **WHEN** a session's entries span more than one cwd and switch branch
- **THEN** the cwd SHALL be the most common one and the branch the last one seen
- Source: `tests/test_project_entity.py::test_cwd_uses_most_common_and_branch_uses_last_seen`

### Requirement: Project identity from the working directory
The system SHALL derive a session's project from its working directory: the enclosing git repository's folder name when the directory exists on the indexing machine, otherwise the directory's last path segment, lowercased for matching, with hyphens and underscores shown as spaces. Sessions resolving to the same project SHALL share one project record (see `docs/DOMAIN.md`, Project), and the raw project folder name SHALL still be kept on the session.

#### Scenario: Nested inside a repository
- **WHEN** the cwd is `my-repo/src/lib` and `my-repo` holds `.git`
- **THEN** the project SHALL be `my repo`
- Source: `tests/test_project_identity.py::test_uses_git_root_when_cwd_is_nested_inside_a_repo`

#### Scenario: No repository or missing directory
- **WHEN** the cwd has no enclosing repository, or doesn't exist on this machine
- **THEN** the project SHALL come from its last path segment, for example `demo project`
- Source: `tests/test_project_identity.py::test_falls_back_to_last_segment_when_no_git_root`, `tests/test_project_identity.py::test_falls_back_to_last_segment_when_path_does_not_exist`

#### Scenario: No working directory
- **WHEN** no entry carries a cwd
- **THEN** the session SHALL have no project identity (no `projects` row), though it still carries its folder-derived `project` and `project_name`
- Source: `tests/test_project_identity.py::test_empty_cwd_returns_none`

#### Scenario: Case-only differences merge
- **WHEN** two sessions' cwds end in `Time-Tracking` and `time-tracking`
- **THEN** both SHALL belong to the single project `time tracking`
- Source: `tests/test_project_identity.py::test_merges_case_insensitively`, `tests/test_project_entity.py::test_differently_cased_project_dirs_merge_into_one_projects_row`

#### Scenario: Project record created and raw folder kept
- **WHEN** a session is indexed
- **THEN** a project record SHALL exist for its project and the session SHALL still carry its raw project folder name
- Source: `tests/test_project_entity.py::test_indexing_a_session_creates_a_projects_row`, `tests/test_project_entity.py::test_raw_project_folder_name_is_still_kept_on_sessions`

#### Scenario: Configured name override
- **WHEN** `project_names` in config maps the raw folder name or the project id to a name
- **THEN** that name SHALL be used as the project's display name (a session's own `project_name` takes it at first index but isn't refreshed on re-index)
- Source: (untested) `session_index/indexer.py` `_resolve_project_display`

### Requirement: Indexing machine recorded
The system SHALL record the hostname of the machine that indexed a session, updated on every re-parse.

#### Scenario: Hostname written
- **WHEN** a session is indexed
- **THEN** its machine SHALL be the indexing machine's hostname
- Source: `tests/test_machine_and_tags.py::test_machine_is_the_real_hostname`, `tests/test_machine_and_tags.py::test_indexing_writes_machine_column`

### Requirement: Client attribution
When clients are configured, the system SHALL assign a session the first configured client found (case-insensitively) in its first ten prompts, else in its folder-derived project name (or its `project_names` mapping), else the configured default client (`Personal` unless set). With no clients configured it SHALL assign no client.

#### Scenario: No clients configured
- **WHEN** the clients list is empty
- **THEN** the session SHALL have no client
- Source: `tests/test_client_detection.py::test_no_clients_configured_leaves_client_none`

#### Scenario: Project name matches
- **WHEN** the session's project name contains a configured client name
- **THEN** the session SHALL get that client
- Source: `tests/test_client_detection.py::test_matching_project_name_wins_over_default`

#### Scenario: Nothing matches
- **WHEN** clients are configured but none match
- **THEN** the session SHALL get the default client, `Personal` unless `default_client` is set
- Source: `tests/test_client_detection.py::test_unmatched_session_falls_back_to_default_client`, `tests/test_client_detection.py::test_default_client_is_configurable`

#### Scenario: Prompt mentions a client
- **WHEN** one of the session's first ten prompts mentions a configured client
- **THEN** the session SHALL get that client
- Source: (untested) `session_index/indexer.py` `_parse_session`
