# configuration Specification

## Purpose

How `sessions` and the topic-capture hook resolve their settings from `~/.session-index/config.json`, the
`SESSION_INDEX_*` environment variables and the built-in defaults, and what they do with input they can't use.

## Requirements

### Requirement: Settings resolve from options, environment, config file and defaults
Each setting SHALL take its value from, in order of priority:
1. a command-line option, where one exists (such as `--db-path`);
2. the matching environment variable (`SESSION_INDEX_DB`, `SESSION_INDEX_TOPICS`);
3. `config.json`;
4. the built-in default.

The projects directories SHALL resolve as the multi-projects-dir requirements specify. A key whose value in `config.json` is `null` SHALL count as absent. A key the package doesn't use SHALL be ignored without a message.

#### Scenario: Environment overrides the file
- **WHEN** `config.json` sets `db_path` and `SESSION_INDEX_DB` is also set
- **THEN** the database path SHALL be the environment variable's value
- Source: `tests/test_config_records.py::test_env_overrides_config_file` (written in this change)

#### Scenario: Missing file
- **WHEN** there is no `config.json`
- **THEN** every setting SHALL have its default value
- Source: `tests/test_config_records.py::test_missing_file_gives_defaults` (written in this change)

### Requirement: An unusable config file never stops a command
A `config.json` that can't be read or decoded, isn't valid JSON, or holds valid JSON that isn't an object SHALL be treated as absent. `sessions` SHALL print one line to stderr saying so, and SHALL otherwise behave as though there were no file. The topic-capture hook SHALL print nothing about config.

#### Scenario: File that isn't an object
- **WHEN** `config.json` holds `[]`
- **THEN** `sessions stats` SHALL run with the default settings, print one stderr line about the file, and exit 0
- Source: `tests/test_config_records.py::test_non_object_file_reads_as_absent` (written in this change)

#### Scenario: File that isn't valid JSON
- **WHEN** `config.json` holds `{"clients": ["Acme"],}` (a trailing comma)
- **THEN** `sessions stats` SHALL run with the default settings, print one stderr line about the file, and exit 0
- Source: `tests/test_config_records.py::test_invalid_json_file_reads_as_absent` (written in this change)

### Requirement: A wrongly typed config value falls back
A key whose value has the wrong type, checked down to every element of a list or map, SHALL be ignored as though absent, so that setting falls back to its environment variable, default or projects-directory resolution. `sessions` SHALL print one stderr line for each ignored key, naming the key and the type it expects. The topic-capture hook SHALL print nothing about config.

#### Scenario: Wrongly typed values
- **WHEN** `config.json` holds `{"clients": "Acme", "idle_gap_minutes": "15", "projects_dir": 5}`
- **THEN**:
  - `clients` and `idle_gap_minutes` SHALL have their default values;
  - the projects directories SHALL resolve as though `projects_dir` were absent;
  - `sessions` SHALL print one stderr line naming each of the three keys.
- Source: `tests/test_config_records.py::test_wrongly_typed_values_fall_back_with_a_warning` (written in this change)

#### Scenario: Integer setting given a fraction or a boolean
- **WHEN** `config.json` holds `{"idle_gap_minutes": 15.5}` or `{"idle_gap_minutes": true}`
- **THEN** `idle_gap_minutes` SHALL have its default value, and `sessions` SHALL print one stderr line naming it
- Source: `tests/test_config_records.py::test_integer_setting_rejects_fraction_and_bool` (written in this change)

#### Scenario: Hook with an unusable config
- **WHEN** the topic-capture hook handles a `SessionEnd` event for a session with a transcript, and `config.json` holds `[]` or a wrongly typed value
- **THEN** it SHALL exit 0 and print nothing about config
- Source: `tests/test_config_records.py::test_hook_is_silent_about_config_problems` (written in this change)
