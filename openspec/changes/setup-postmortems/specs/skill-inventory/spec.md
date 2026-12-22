# Spec Delta

## Purpose
Tell which skills and slash commands in the index still have a definition on disk, so `sessions skills --retired` can list the ones that were used once and are now gone (deleted, renamed, or from a plugin no longer installed).

## ADDED Requirements

### Requirement: Where definitions are looked for
A skill or slash command SHALL count as defined when its name, with any leading `/` removed, matches one of the names below. A skill folder's names are its folder name and the `name` in its `SKILL.md` frontmatter, when it has one.
- **Config directories** (the parent of each projects directory, `--projects-dir` included): a skill in `skills/` or `skills/synced/`, or a `commands/**/<name>.md` file, named `<folder>:<name>` in a subfolder.
- **Plugins** listed in a config directory's `plugins/installed_plugins.json`: a skill in `skills/` or directly in the install path, a `SKILL.md` at the install path's root, or a `commands/` file. Each is named `<plugin>:<name>`, where `<plugin>` is the part of the plugin's key before `@`, and a skill also by its bare name. A frontmatter `name` that already starts `<plugin>:` SHALL NOT be prefixed again.
- **Projects**: a skill or command under `.claude/` in the `cwd` of any session that used the name, or in a parent folder of it up to the repository root (the nearest folder holding `.git`; with none, only the `cwd`). A name `<path>:<name>` also matches a skill in `<path>/.claude/skills/` under any of those folders.
- **Built-ins**: the shipped list of Claude Code's built-in commands and bundled skills.

A missing or unreadable file or folder SHALL count as defining nothing and SHALL NOT be an error. A `SKILL.md` with no readable frontmatter SHALL still define its folder name.

#### Scenario: User skill
- **WHEN** a config directory has `skills/save-session/SKILL.md`
- **THEN** skill `save-session` and slash command `/save-session` SHALL both count as defined
- Source: `tests/test_skill_inventory.py::test_user_skill_defined` (written in this change)

#### Scenario: Plugin skill
- **WHEN** `installed_plugins.json` lists `superpowers@claude-plugins-official` at a path holding `skills/brainstorming/SKILL.md`
- **THEN** `superpowers:brainstorming` and `brainstorming` SHALL both count as defined, and `other:brainstorming` SHALL NOT
- Source: `tests/test_skill_inventory.py::test_plugin_skill_namespaced` (written in this change)

#### Scenario: Plugin skill outside a skills folder
- **WHEN** a listed plugin `code-quality` has `clean-code/SKILL.md` directly in its install path
- **THEN** `code-quality:clean-code` SHALL count as defined
- Source: `tests/test_skill_inventory.py::test_plugin_skill_at_top_level` (written in this change)

#### Scenario: Name from frontmatter
- **WHEN** a listed plugin `oh-my-claudecode` has `skills/plan/SKILL.md` with frontmatter `name: omc-plan`
- **THEN** `oh-my-claudecode:omc-plan` and `oh-my-claudecode:plan` SHALL both count as defined
- Source: `tests/test_skill_inventory.py::test_frontmatter_name_defined` (written in this change)

#### Scenario: Skill at a plugin's root
- **WHEN** a listed plugin `reviewer` has a `SKILL.md` at its install path's root with frontmatter `name: review`
- **THEN** `reviewer:review` SHALL count as defined
- Source: `tests/test_skill_inventory.py::test_plugin_root_skill_defined` (written in this change)

#### Scenario: Skill in a parent folder
- **WHEN** a session's `cwd` is `repo/packages/web`, `repo` holds `.git` and `.claude/skills/deploy/SKILL.md`, and the folder above `repo` holds `.claude/skills/other/SKILL.md`
- **THEN** `deploy` SHALL count as defined and `other` SHALL NOT
- Source: `tests/test_skill_inventory.py::test_parent_folders_up_to_repo_root` (written in this change)

#### Scenario: Nested skill
- **WHEN** a session in `repo` used `apps/web:deploy`, and `repo/apps/web/.claude/skills/deploy/SKILL.md` exists
- **THEN** `apps/web:deploy` SHALL count as defined
- Source: `tests/test_skill_inventory.py::test_nested_skill_defined` (written in this change)

#### Scenario: Project command in a subfolder
- **WHEN** a session's `cwd` has `.claude/commands/opsx/apply.md`
- **THEN** `/opsx:apply` SHALL count as defined
- Source: `tests/test_skill_inventory.py::test_project_command_subfolder` (written in this change)

#### Scenario: Built-in command
- **WHEN** a session ran `/clear`
- **THEN** `/clear` SHALL count as defined through the built-in list
- Source: `tests/test_skill_inventory.py::test_builtin_defined` (written in this change)

#### Scenario: Unreadable plugin list
- **WHEN** a config directory's `installed_plugins.json` is not valid JSON
- **THEN** the other locations SHALL still be read, and no error SHALL be raised
- Source: `tests/test_skill_inventory.py::test_bad_plugin_list_ignored` (written in this change)

### Requirement: Retired skills
`sessions skills --retired` SHALL list each skill and slash command with uses in the index and no definition, with its source, total uses, number of sessions and the date of its last use (for a session with no event log, the session's last activity), newest first. `--agents` SHALL count subagent uses too. `--retired` with a skill name SHALL be an error with exit status 2. When nothing is retired, it SHALL say so. After a list, it SHALL print a note that skills from folders added with `--add-dir`, project skills whose folder is gone, and commands a plugin's code adds can be listed though they still exist.

#### Scenario: A removed plugin
- **WHEN** the index has 6 uses of `timesheet-tools:month-calendar` across 3 sessions, last on 2026-11-02, and no plugin named `timesheet-tools` is installed
- **THEN** `sessions skills --retired` SHALL list it with source `tool`, 6 uses, 3 sessions and 2026-11-02, followed by the note
- Source: `tests/test_skill_inventory.py::test_retired_listed` (written in this change)

#### Scenario: Used only in sessions with no event log
- **WHEN** skill `old-one` was used only in a session last indexed before the event log existed, whose last activity was 2026-02-03, and it has no definition
- **THEN** `sessions skills --retired` SHALL list it with 2026-02-03
- Source: `tests/test_skill_inventory.py::test_session_without_an_event_log_counts` (written in this change)

#### Scenario: Defined skills are not listed
- **WHEN** every skill with uses has a definition
- **THEN** `sessions skills --retired` SHALL print that no used skill is missing a definition
- Source: `tests/test_skill_inventory.py::test_nothing_retired` (written in this change)

#### Scenario: Flag and name together
- **WHEN** `sessions skills save-session --retired` runs
- **THEN** it SHALL exit with status 2 and print the usage error
- Source: `tests/test_skill_inventory.py::test_retired_with_name_is_an_error` (written in this change)
