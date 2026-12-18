## Why

`--env` was a substring match on the stored `source_env` path, so:
- `--env current` with `CLAUDE_CONFIG_DIR=~/.claude` also matched `~/.claude-work`, `~/.claude-personal` and every other sibling;
- `--env work` also matched a `~/.claude-work2` directory;
- `--env claude` matched every environment.

This was found while adding `--env` tests in `fix-session-accounting`.

## What Changes

- **`--env <name>`** (no `/`) matches environments whose `env:<name>` label equals the name exactly. An unknown name exits 1 with `No environment named '<name>'. Known: a, b, c`.
- **`--env <path>`** (contains `/`) matches that one config directory exactly. `~` is expanded, a relative path is resolved against the current directory, and a trailing `/` or `/projects` is ignored. A path that matches no indexed environment prints a warning listing the known directories, but still succeeds.
- **`--env current`** resolves `CLAUDE_CONFIG_DIR` the same way (so a relative value with no `/` is still a directory) and matches it exactly. If no sessions come from it, the result is empty, not an error.
- `recent`, `find` and `analytics` (CLI and Python API) share one rule: `search.env_matches`, applied through `env_condition` as `source_env IN (...)`.
- `_env_label` reuses `search.env_name`, so the label and the filter can't disagree.

## Known limits

- The Python API (`find(env=...)`, `analytics(env=...)`) takes an already-resolved name or absolute path and doesn't validate it. Only the CLI resolves `current` and rejects unknown names.
- Two directories with the same label name (`/a/.claude-work` and `/b/.claude-work`) are both selected by `--env work`. The `by_env` breakdowns still list them as separate `env:work` rows.

## Behavior changes

- Partial names no longer match: `--env pers` is now an error that lists the known names.
- The documented workaround `--env /.claude/` for the default environment no longer works. It is now a path that matches nothing. Use `--env claude`, which now means only the default `~/.claude`.

## Impact

`session_index/search.py`, `analyzer.py` and `cli.py`; README, CLAUDE.md and SKILL.md. Tests: the new `tests/test_env_matching.py`. In `tests/test_session_accounting.py`, the test that recorded the old substring behavior is removed and two tests are renamed.
