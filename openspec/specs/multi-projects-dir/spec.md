## Purpose

Defines requirements for indexing Claude sessions from multiple projects directories, enabling users to aggregate sessions from separate Claude environments (e.g., personal, work, Bedrock) into a single database with per-environment filtering.

## Requirements

### Requirement: Config accepts multiple project directories
The system SHALL accept a list of Claude projects directories in place of a single directory. A single path value SHALL be treated as a one-element list for backward compatibility.

#### Scenario: Single path in config (backward compat)
- **WHEN** `~/.session-index/config.json` contains `"projects_dir": "/path/to/projects"`
- **THEN** the system SHALL index that one directory, unchanged from prior behavior

#### Scenario: Multiple paths via config file
- **WHEN** `~/.session-index/config.json` contains `"projects_dirs": ["/path/a", "/path/b"]`
- **THEN** the system SHALL index sessions from both directories into a single database

#### Scenario: Multiple paths via environment variable
- **WHEN** `SESSION_INDEX_PROJECTS` is set to `/path/a:/path/b` (colon-separated)
- **THEN** the system SHALL index sessions from both `/path/a` and `/path/b`

#### Scenario: Single path via environment variable (backward compat)
- **WHEN** `SESSION_INDEX_PROJECTS` is set to a single path with no colon
- **THEN** the system SHALL index that one directory, unchanged from prior behavior

### Requirement: Indexer walks all configured directories
The system SHALL index sessions from every configured projects directory in a single incremental or backfill pass.

#### Scenario: Backfill across multiple directories
- **WHEN** the user runs `sessions index --backfill` with two directories configured
- **THEN** the system SHALL index all sessions found in both directories into the same database

#### Scenario: Incremental index across multiple directories
- **WHEN** the user runs `sessions index` with two directories configured
- **THEN** the system SHALL check both directories for new or modified sessions and index any changes

#### Scenario: Session ID uniqueness across environments
- **WHEN** two configured directories contain sessions with distinct UUID filenames
- **THEN** the system SHALL index all sessions without collision, using the UUID as the primary key

### Requirement: CLI flag accepts multiple project directories
The `--projects-dir` flag SHALL be repeatable to allow specifying multiple directories from the command line.

#### Scenario: Multiple --projects-dir flags
- **WHEN** the user runs `sessions --projects-dir /path/a --projects-dir /path/b index`
- **THEN** the system SHALL index sessions from both `/path/a` and `/path/b`

### Requirement: Sessions record their source environment
Each indexed session SHALL store the projects directory it was found in as `source_env`. This enables per-environment filtering without relying on file path string matching at query time.

#### Scenario: source_env populated on index
- **WHEN** a session JSONL file is indexed from `/path/a/project/session.jsonl`
- **THEN** the session record SHALL have `source_env` set to `/path/a`

#### Scenario: source_env backfilled for existing sessions
- **WHEN** a user runs `sessions index --backfill` after upgrading to this version
- **THEN** `source_env` SHALL be populated for all existing sessions by matching `file_path` against the configured `projects_dirs`

### Requirement: Queries default to all environments
Browse and filter commands (`recent`, `find`, `analytics`) SHALL return results from all configured environments by default.

#### Scenario: recent with no filter
- **WHEN** the user runs `sessions recent`
- **THEN** the system SHALL return the most recent sessions across all indexed environments

### Requirement: --env flag filters to a specific environment
The `--env` flag on `recent`, `find`, and `analytics` commands SHALL restrict results to sessions whose `source_env` contains the given substring.

#### Scenario: --env with substring match
- **WHEN** the user runs `sessions recent --env personal` (or `find` or `analytics` with `--env`)
- **THEN** the system SHALL return only sessions where `source_env` contains `"personal"` (e.g., `~/.claude-personal/projects`)
- Source: `tests/test_session_accounting.py::test_env_substring_filters_session_lists`, `tests/test_session_accounting.py::test_env_substring_filters_analytics`

#### Scenario: --env current resolves to CLAUDE_CONFIG_DIR
- **WHEN** the user runs `sessions recent --env current` (or `find` or `analytics`) and `CLAUDE_CONFIG_DIR` is set
- **THEN** the system SHALL filter to sessions whose `source_env` contains `CLAUDE_CONFIG_DIR`
- Source: `tests/test_session_accounting.py::test_env_current_resolves_claude_config_dir`

#### Scenario: --env current without CLAUDE_CONFIG_DIR
- **WHEN** the user runs `sessions recent --env current` (or `find` or `analytics`) and `CLAUDE_CONFIG_DIR` is not set
- **THEN** the system SHALL print a clear error: `--env current requires CLAUDE_CONFIG_DIR to be set`, and exit with status 1
- Source: `tests/test_session_accounting.py::test_env_current_without_claude_config_dir_is_an_error`

### Requirement: Session display includes environment label
Session lists from `search`, `recent`, `find` and `resume` SHALL include an `env:<name>` label derived from the tail of `source_env` on each session whose `source_env` is set, whether or not other environments are present. The `analytics` by-environment section and `cost --by env` SHALL label their environment buckets the same way. `audit first-tool`, `report memory`, `files`, `tools` and `skills` SHALL NOT show an environment label.

#### Scenario: env label in output
- **WHEN** a session result has `source_env` of `/Users/craig/.claude-personal/projects`
- **THEN** the display SHALL include the label `env:personal` in the session summary line
- Source: `tests/test_cli_characterization.py::test_recent_excludes_automated_by_default`, `tests/test_analytics_breakdown.py::test_format_analytics_shows_breakdowns_and_cost_column`, `tests/test_session_accounting.py::test_env_substring_filters_session_lists`

#### Scenario: env label derivation
- **WHEN** `source_env` is `/Users/craig/.claude-work/projects`
- **THEN** the label SHALL be `env:work` (a trailing `/projects` is dropped, then the last path segment is used with any `.claude-` prefix removed)
- Source: `tests/test_session_accounting.py::test_env_label`

#### Scenario: Default environment label
- **WHEN** `source_env` is `/Users/craig/.claude/projects`
- **THEN** the label SHALL be `env:claude`
- Source: `tests/test_session_accounting.py::test_env_label`

#### Scenario: Custom directory label
- **WHEN** `source_env` is a custom path such as `/custom/sessions`
- **THEN** the label SHALL be the last path segment unchanged, `env:sessions`
- Source: `tests/test_session_accounting.py::test_env_label`

#### Scenario: Newer report commands carry no label
- **WHEN** the user runs `sessions audit first-tool` or `sessions report memory`
- **THEN** the per-session lines SHALL show short ID, date, project or counts and title, with no `env:<name>` label
- Source: (untested): `session_index/cli.py` `_cmd_audit_first_tool`, `_print_memory_report`

### Requirement: Automatic discovery of sibling environments when unconfigured
When no explicit configuration is present (no `overrides`, no `SESSION_INDEX_PROJECTS`, no `projects_dirs`/`projects_dir` in `config.json`, no `CLAUDE_CONFIG_DIR`), the system SHALL discover multi-environment directories on its own by globbing sibling `~/.claude-*/projects` directories, rather than requiring shell-side cooperation to export them.

#### Scenario: Sibling environments present, nothing explicitly configured
- **WHEN** no explicit configuration is present and `~/.claude-personal/projects` and `~/.claude-work/projects` both exist on disk
- **THEN** the system SHALL index sessions from `~/.claude/projects`, `~/.claude-personal/projects`, and `~/.claude-work/projects`

#### Scenario: No sibling environments present
- **WHEN** no explicit configuration is present and no `~/.claude-*/projects` directories exist besides the default
- **THEN** the system SHALL index only `~/.claude/projects`, unchanged from prior behavior

#### Scenario: Explicit configuration takes precedence over discovery
- **WHEN** `SESSION_INDEX_PROJECTS`, `config.json` (`projects_dirs` or `projects_dir`), or `CLAUDE_CONFIG_DIR` is set
- **THEN** the system SHALL use that configuration exactly as specified and SHALL NOT additionally glob for sibling `~/.claude-*/projects` directories
