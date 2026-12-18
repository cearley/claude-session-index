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
The system SHALL derive a session's project id from its working directory: the lowercased full path of the enclosing git repository when the directory exists on the indexing machine, else of the directory itself. Its display name SHALL be that path's last segment with hyphens and underscores shown as spaces. Sessions with the same id SHALL share one project record (see `docs/DOMAIN.md`, Project), and the raw project folder name SHALL still be kept on the session.

#### Scenario: Nested inside a repository
- **WHEN** the cwd is `my-repo/src/lib` and `my-repo` holds `.git`
- **THEN** the project id SHALL be the lowercased full path of `my-repo` and its display name `my repo`
- Source: `tests/test_project_identity.py::test_uses_git_root_when_cwd_is_nested_inside_a_repo`, `tests/test_session_accounting.py::test_project_id_is_the_lowercased_full_git_root_path`

#### Scenario: No repository or missing directory
- **WHEN** the cwd has no enclosing repository, or doesn't exist on this machine
- **THEN** the project id SHALL be the lowercased cwd, for example `/users/testuser/work/demo-project`, with display name `demo project`
- Source: `tests/test_project_identity.py::test_falls_back_to_the_cwd_when_no_git_root`, `tests/test_project_identity.py::test_falls_back_to_the_cwd_when_path_does_not_exist`, `tests/test_session_accounting.py::test_project_id_is_the_lowercased_cwd_without_a_git_root`

#### Scenario: No working directory
- **WHEN** no entry carries a cwd
- **THEN** the session SHALL have no project identity (no `projects` row), though it still carries its folder-derived `project` and `project_name`
- Source: `tests/test_project_identity.py::test_empty_cwd_returns_none`

#### Scenario: Case-only differences merge
- **WHEN** two sessions' cwds are `/Users/testuser/work/Time-Tracking` and `/Users/testuser/work/time-tracking`
- **THEN** both SHALL belong to the single project `/users/testuser/work/time-tracking`
- Source: `tests/test_project_identity.py::test_merges_case_insensitively`, `tests/test_session_accounting.py::test_cost_by_project_groups_by_project_identity`

#### Scenario: Project record created and raw folder kept
- **WHEN** a session is indexed
- **THEN** a project record SHALL exist for its project and the session SHALL still carry its raw project folder name
- Source: `tests/test_project_entity.py::test_indexing_a_session_creates_a_projects_row`, `tests/test_project_entity.py::test_raw_project_folder_name_is_still_kept_on_sessions`

#### Scenario: Configured name override
- **WHEN** `project_names` in config maps the raw folder name, the full-path project id (in any case), or the old short id (the lowercased display name) to a name
- **THEN** that name SHALL be used as the project's display name (a session's own `project_name` takes it at first index but isn't refreshed on re-index)
- Source: `tests/test_session_accounting.py::test_project_names_override_accepts_dir_name_full_id_and_old_short_key`, `tests/test_session_accounting.py::test_project_names_path_keys_work_in_natural_case`

#### Scenario: Same folder name, different parents
- **WHEN** two sessions' cwds are `/x/clientA/api` and `/x/clientB/api`
- **THEN** they SHALL be two projects, both displayed as `api`
- Source: `tests/test_project_identity.py::test_same_folder_name_under_different_parents_stays_separate`, `tests/test_project_entity.py::test_same_named_project_dirs_under_different_parents_are_two_projects_rows`, `tests/test_session_accounting.py::test_same_folder_name_under_different_parents_stays_two_projects`

#### Scenario: Existing rows pick up new ids
- **WHEN** a row with an old short project id and an older parser version, whose transcript still exists, is seen by the next incremental index
- **THEN** it SHALL be on the full-path id, and the `projects` row no session references any more SHALL be deleted
- Source: `tests/test_session_accounting.py::test_old_short_ids_are_replaced_and_their_projects_rows_pruned_on_the_next_pass`

#### Scenario: Filesystem root
- **WHEN** the cwd is `/`
- **THEN** the project id and display name SHALL both be `/`
- Source: `tests/test_session_accounting.py::test_root_cwd_has_a_display_name`

#### Scenario: Unreferenced project records pruned
- **WHEN** a backfill or incremental pass finishes
- **THEN** every `projects` row that no session points at SHALL be deleted
- Source: `tests/test_session_accounting.py::test_backfill_prunes_projects_rows_no_session_references`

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

### Requirement: --project text also matches the project's name
A `--project <text>` substring filter (on `find`, `resume`, `activity`, `analytics` and `audit first-tool`, and `find --exclude-project`) SHALL match a session whose legacy project name, raw project folder or project record name contains the text, so a label copied from a report works as input.

#### Scenario: Label from a report
- **WHEN** a project is named `Acme API` through `project_names` and the user passes `--project "Acme API"`
- **THEN** `find`, `resume`, `activity` and `analytics` SHALL keep only that project's sessions, and `find --exclude-project "Acme API"` SHALL leave them out
- Source: `tests/test_session_accounting.py::test_project_filter_matches_the_project_name_label`

### Requirement: Short project ids migrate without the transcript
When the index is opened for writing, the system SHALL move every session still on a pre-full-path short project id to a full-path id computed from its stored working directory, whether or not its transcript still exists, then upsert its project record (honoring `project_names`, with `first_seen` the earliest start of its sessions) and delete records no session references.

#### Scenario: Frozen row
- **WHEN** a session on the short id `demo project` has had its transcript deleted
- **THEN** opening the index SHALL move it to `/users/testuser/work/demo-project`, with a project record named `demo project` whose `first_seen` is the session's start, and the short-id record SHALL be gone
- Source: `tests/test_session_accounting.py::test_frozen_row_with_deleted_transcript_migrates_to_the_full_path_id`, `tests/test_session_accounting.py::test_migration_honors_project_names`

#### Scenario: Idempotent
- **WHEN** the index is opened again after a migration
- **THEN** sessions and project records SHALL be unchanged
- Source: `tests/test_session_accounting.py::test_migration_is_idempotent`

#### Scenario: Another writer holds the lock
- **WHEN** short ids remain and another process holds the database write lock past the busy timeout
- **THEN** opening the index SHALL still succeed, leave the short ids unchanged, and migrate them on a later open
- Source: `tests/test_session_accounting.py::test_migration_waits_while_another_writer_holds_the_lock`

### Requirement: A missing working directory keeps its stored project
When a session's working directory no longer exists (so the git root can't be found), the system SHALL use the session's stored project id to choose the root among the directory's ancestors: the ancestor whose path is that id, or, for an old short id, the outermost ancestor whose display name it is. With no match, the root SHALL be the working directory itself.

#### Scenario: Short id names an ancestor
- **WHEN** a session's cwd `/w/app/frontend` is gone and its stored id is `app`
- **THEN** a migration or re-parse SHALL give it the id `/w/app`
- Source: `tests/test_session_accounting.py::test_migration_walks_up_to_the_ancestor_the_short_id_named`, `tests/test_session_accounting.py::test_reparse_with_a_short_hint_walks_up_to_its_ancestor`

#### Scenario: Nested folder with the same name
- **WHEN** a session's cwd `/w/app/packages/app` is gone and its stored id is `app`
- **THEN** its id SHALL be `/w/app`, the outermost match, since the old short id came from the git root
- Source: `tests/test_session_accounting.py::test_resolve_project_identity_uses_the_hint_only_when_cwd_is_gone`

#### Scenario: Full-path id kept on re-parse
- **WHEN** a session's cwd `/w/app/frontend` is gone and its stored id is `/w/app`
- **THEN** a forced re-parse SHALL keep `/w/app`
- Source: `tests/test_session_accounting.py::test_reparse_with_a_full_path_hint_keeps_the_id`, `tests/test_session_accounting.py::test_resolve_project_identity_uses_the_hint_only_when_cwd_is_gone`

#### Scenario: Existing directory ignores the stored id
- **WHEN** the cwd exists
- **THEN** the git-root walk SHALL decide the id, whatever is stored
- Source: `tests/test_session_accounting.py::test_existing_cwd_ignores_the_hint`

### Requirement: The short-id migration runs once
The short-id migration SHALL run as a schema upgrade step, once per database. After it has committed, opening the index SHALL NOT check for short ids again.

#### Scenario: Runs only once
- **WHEN** the migration step has committed and a short id is later written to a session
- **THEN** opening the index again SHALL leave that id unchanged
- Source: `tests/test_schema_migrations.py::test_short_id_step_runs_once`
