## ADDED Requirements

### Requirement: --project text also matches the project's name
A `--project <text>` substring filter (on `find`, `resume`, `activity`, `analytics` and `audit first-tool`, and `find --exclude-project`) SHALL match a session whose legacy project name, raw project folder or project record name contains the text, so a label copied from a report works as input.

#### Scenario: Label from a report
- **WHEN** a project is named `Acme API` through `project_names` and the user passes `--project "Acme API"`
- **THEN** `find`, `resume`, `activity` and `analytics` SHALL keep only that project's sessions, and `find --exclude-project "Acme API"` SHALL leave them out
- Source: `tests/test_session_accounting.py::test_project_filter_matches_the_project_name_label`

### Requirement: Short project ids migrate without the transcript
When the index is opened for writing, the system SHALL move every session still on a pre-full-path short project id to a full-path id computed from its stored working directory, whether or not its transcript still exists, then upsert its project record (honoring `project_names`, with `first_seen` the earliest start of its sessions) and delete records no session references. Once no short ids remain this SHALL be a single cheap check.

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

## MODIFIED Requirements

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
