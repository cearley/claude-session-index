# Tasks

The work is test-first: write each test, watch it fail, then implement. `uv run pytest` and `just lint` must pass
on every commit. A size message whose count changed is regenerated in the same commit, with `--allow-growth` only
for that rewording; list each in the PR.

After each group:
- run the old-vs-new CLI comparison (`scripts/cli_compare.sh <previous commit>`, task 0.1), which copies one
  read-only DB snapshot to /tmp and deletes the copies afterwards;
- check script mode for the commands the group changes;
- get a code-reviewer pass;
- make one commit.

In-process tests patch `config.CONFIG_FILE` and `_load_config_file`. Subprocess tests set `HOME` and
`SESSION_INDEX_PROJECTS` to tmp dirs. No test touches the real DB or config. Under D7, if any other function over
the complexity threshold needs changes, the work stops and the question goes back to the user.

## 0. Comparison harness (commit 0, `chore:`)

- [x] 0.1 Commit the comparison harness as `scripts/cli_compare.sh`, from A0c's `/tmp/a0c/compare.sh` and its
  command lists, with no personal paths: it finds the repo with `git rev-parse`, takes the DB and config to
  snapshot as arguments (defaulting to the configured ones), and works in a `mktemp -d` directory. Add
  `--project .` for find, analytics, activity, resume and audit first-tool. Verify that it reports IDENTICAL for
  HEAD against itself.

## 1. Typed, checked config (commit 1, `fix:`)

- [x] 1.1 Write characterization tests for projects-dir resolution:
  - a `projects_dirs` list, and an empty one (no directories, no discovery);
  - a `projects_dirs` string;
  - `projects_dir`;
  - `SESSION_INDEX_PROJECTS`;
  - `CLAUDE_CONFIG_DIR`;
  - sibling-dir discovery.

  Also write tests that each setting resolves to today's value from a valid file, and that `init_config()` writes
  today's bytes. Verify they pass on the unchanged code.
- [x] 1.2 Write `tests/test_config_records.py` with the spec delta's Source tests. Watch the new behavior fail. The
  hook test uses an event that reads config (SessionEnd with a transcript) and a writable tmp DB.
- [x] 1.3 Add `records/settings.py`, `load_config()` and `report_problems()` (D5, D6). Point the getters and
  `get_projects_dirs()` at the record. Change `get_project_names` only as D7 allows. Verify:
  - the suite, the 1.1 characterization tests and the multi-projects-dir and env-matching tests pass unchanged;
  - `verify-config-resolution` passes;
  - the comparison reports IDENTICAL;
  - script mode runs `sessions stats` with a malformed config.

  Then measure the pyright total, and set A0d's target in this file. *Measured after group 1: 874 (from 914;
  config.py 42 → 2). Target for A0d: ≤ 700, since most of cli.py's 267 come from reading the namespace.*

## 2. The parser moves out of `cli.py` (commit 2, `refactor:`)

- [x] 2.1 Move `build_parser(handlers)` and the argparse `type=` functions into `session_index/cli_args.py` (D4)
  with no other change. Add a test that `cli.SUBCOMMANDS` equals the parser's top-level choices. Verify:
  - A0c's `--help` and error captures pass unchanged;
  - script mode imports and runs a search;
  - the comparison reports IDENTICAL.

## 3. Typed CLI arguments (commit 3, `refactor:`)

- [x] 3.1 Write the mapping tests (D2):
  - `args_as` builds a record from a matching namespace, and names the missing and extra names;
  - every subcommand's minimal command line maps to its record, and so does `--project .` for each of the five
    commands that take it;
  - the scan fails if a `_cmd_*` handler doesn't call `args_as`, or reads `args.` anywhere else.

  Watch them fail, then add `args_as` and the records (D1).
- [x] 3.2 Make `_resolve_dot_project` always set `project_id`, and `_cost_since` take values (D3). Then convert
  every handler, and update the tests that build fake namespaces (D8). Verify:
  - the suite and the characterization tests pass;
  - `cli.py` hasn't grown;
  - `cli.main` and `_cmd_stats` are still at or under the threshold;
  - the comparison reports IDENTICAL;
  - script mode runs a search, `stats` and `cost`.

  Record the pyright total against the target. *Recorded: 639, against the target of ≤ 700.*

## 4. Wrap-up (commit 4, `docs:`)

- [ ] 4.1 Update the docs:
  - `docs/TYPES.md`: the boundary pattern, with namespace and config examples;
  - README: each config key's type and the warning;
  - CLAUDE.md: architecture (`cli_args.py`, `records/args.py`, `records/settings.py`), test counts and
    `scripts/cli_compare.sh`;
  - the roadmap: A0d done, with the pyright total.

## Workflow follow-up

- Ask before pushing, then open one PR (`--repo cearley/claude-session-index`). Leave release PR #3 open.
- After the PR merges, archive this change and check that `openspec/specs/configuration/spec.md` exists.
