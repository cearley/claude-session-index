# Spec Delta

## Purpose
Tell which skills and slash commands in the index still have a definition on disk, so `sessions skills --retired` can list the ones that were used once and are now gone (deleted, renamed, or from a plugin no longer installed).

## ADDED Requirements

### Requirement: Where definitions are looked for
A skill or slash command SHALL count as defined when its name, with any leading `/` removed, matches one of:
- a `skills/<name>/SKILL.md` or `commands/<name>.md` file in any Claude Code config directory the index reads (the parent of each projects directory, `--projects-dir` included), with a command in a subfolder named `<folder>:<name>`;
- the same files, or a `<name>/SKILL.md` directly in the install path, under the install path of any plugin listed in a config directory's `plugins/installed_plugins.json`, named `<plugin>:<name>`, where `<plugin>` is the part of the plugin's key before `@`;
- the same files under `.claude/` in the `cwd` of any session that used it;
- a name in the shipped list of Claude Code's built-in commands and skills.

A missing or unreadable file or folder SHALL count as defining nothing and SHALL NOT be an error.

#### Scenario: User skill
- **WHEN** a config directory has `skills/save-session/SKILL.md`
- **THEN** skill `save-session` and slash command `/save-session` SHALL both count as defined
- Source: `tests/test_skill_inventory.py::test_user_skill_defined` (written in this change)

#### Scenario: Plugin skill
- **WHEN** `installed_plugins.json` lists `superpowers@claude-plugins-official` at a path holding `skills/brainstorming/SKILL.md`
- **THEN** `superpowers:brainstorming` SHALL count as defined, and `brainstorming` SHALL NOT
- Source: `tests/test_skill_inventory.py::test_plugin_skill_namespaced` (written in this change)

#### Scenario: Plugin skill outside a skills folder
- **WHEN** a listed plugin `code-quality` has `clean-code/SKILL.md` directly in its install path
- **THEN** `code-quality:clean-code` SHALL count as defined
- Source: `tests/test_skill_inventory.py::test_plugin_skill_at_top_level` (written in this change)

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
`sessions skills --retired` SHALL list each skill and slash command with uses in the index and no definition, with its source, total uses, number of sessions and the date of its last use, newest first. `--agents` SHALL count subagent uses too. `--retired` with a skill name SHALL be an error with exit status 2. When nothing is retired, it SHALL say so.

#### Scenario: A removed plugin
- **WHEN** the index has 6 uses of `timesheet-tools:month-calendar` across 3 sessions, last on 2026-11-02, and no plugin named `timesheet-tools` is installed
- **THEN** `sessions skills --retired` SHALL list it with source `tool`, 6 uses, 3 sessions and 2026-11-02
- Source: `tests/test_skill_inventory.py::test_retired_listed` (written in this change)

#### Scenario: Defined skills are not listed
- **WHEN** every skill with uses has a definition
- **THEN** `sessions skills --retired` SHALL print that no used skill is missing a definition
- Source: `tests/test_skill_inventory.py::test_nothing_retired` (written in this change)

#### Scenario: Flag and name together
- **WHEN** `sessions skills save-session --retired` runs
- **THEN** it SHALL exit with status 2 and print the usage error
- Source: `tests/test_skill_inventory.py::test_retired_with_name_is_an_error` (written in this change)
