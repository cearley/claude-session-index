# Design

## Context

See proposal.md for the motivation. Current shapes:

- **Dispatch.** `cli.main()` builds one parser, with a subparser per command (17 handlers, including `audit
  first-tool` and `report memory`), parses `sys.argv` and routes bare text to `search`. Then it:
  - resolves `.` in `--project` (`_resolve_dot_project`). This adds `args.project_id` only when `--project .` is
    given, so five handlers read it with `getattr(args, "project_id", None)`: analytics, find, activity, resume
    and audit first-tool;
  - replaces `args.db_path` with a `Path` and sets `args.projects_dirs`;
  - calls `args.func(args)`.
- **Helpers that take `args`.**
  - `_cost_since`, shared by cost, friction and report memory. friction and report memory get synthetic
    `week`/`month` through `set_defaults` only so that `_cost_since` can read them.
  - `_activity_date_range`.
  - `_resolve_dot_project`.
- **Choices.**
  - `--format`, cost `--by` and friction `--by` use `choices=[e.value …]`, so argparse yields a plain `str`, and
    the handlers convert it to the A0c enum.
  - activity's `--by` goes through `type=_activity_grouping`, which already returns `tuple[ActivityDim, ...]`.
  - A0c's tests capture `--help` and the invalid-choice errors.
- **Namespace types.** Reading an attribute of `argparse.Namespace` gives `Any`.
- **Config.** `get_config()` merges `DEFAULTS`, the `config.json` keys that `DEFAULTS` names (non-`null` values
  only), and three env vars, into a cached `dict`.
  - `get_projects_dirs()` reads the raw file itself (`_load_config_file()`) to tell a configured
    `projects_dir`/`projects_dirs` from the default. Only then do `CLAUDE_CONFIG_DIR` and sibling-dir discovery
    apply.
  - Malformed input crashes:
    - a file holding `[]` or `5` crashes any command that reads a setting;
    - `{"projects_dir": 5}` crashes in `Path(5)`;
    - a non-UTF-8 file raises `UnicodeDecodeError`, which the current `except` misses.
  - Tests patch `_load_config_file` and `_cached_config`, and two subscript `DEFAULTS[...]`.
  - `init_config()` writes `DEFAULTS` as a starter file. It has no callers.
- **Size and complexity.** `cli.py` is 1,094 lines, over pylint's 500-line ceiling, and roadmap §4.0 says a
  module already over a limit isn't made bigger.
  - Over complexipy's threshold (15): `config.get_project_names` (18).
  - At or near it: `cli._cmd_stats` (15) and `cli.main` (14).

## Goals / Non-Goals

**Goals:**
- No `_cmd_*` handler or helper in `cli.py` reads the namespace, except to map it.
- Config values have declared types, checked where the file comes in.
- An option added to a subparser without its record field, or the reverse, fails a test.
- CLI output is byte-identical for every valid config.
- `cli.py` doesn't grow.
- Pyright strict findings fall, and the ratchet records the new floor.

**Non-Goals:**
- New options or config keys, or changed help and error text: A0c's captures must pass unchanged.
- Warnings for unknown or misspelt config keys, which stay silently ignored, as today.
- `indexer.main`'s own parser (the legacy `session-index` entry point).
- Transcript entries (A2), and the indexer's upsert dict (`_parse_session`'s refactor).

## Decisions (for approval)

**D1. One argument record per subcommand, with argparse's own types.**
- `session_index/records/args.py` holds one frozen record per subcommand: `SearchArgs`, `CostArgs`,
  `AuditFirstToolArgs` and so on.
- Each record has its subcommand's options plus the global ones, as `main()` leaves them: `db_path: Path` and
  `projects_dirs: tuple[Path, ...]`.
- Fields carry the type argparse actually produces:
  - a `type=` function's return type, which gives activity's `by: tuple[ActivityDim, ...]`;
  - `str` for a `choices=` option, so the handlers keep converting `--format`/`--by` to the enum as they do today
    (`records.CostGrouping(a.by)`). Using `type=` instead would change argparse's invalid-choice message.
  - `X | None` for an option whose default is `None`.
- The records that take `--project` also carry `project_id: str | None` (D3).
- **Alternatives.**
  - A `Namespace` subclass with annotations: subparsers share one namespace, so there's no per-command class to
    pass, and nothing checks it at runtime.
  - A typed-argparse library: it would be the first runtime dependency, against roadmap §4.0.
  - One record for every command: most fields would be `None` for most commands.

**D2. A checked namespace mapping, like A0c's rows.**
- `args_as(cls, namespace) -> cls` builds the record from `vars(namespace)`, minus the dispatch keys. Those are a
  fixed set, `command`, `func`, `audit_command` and `report_command`, checked against the parser by the mapping
  test.
- It raises `ValueError` naming the missing and extra names when the rest isn't exactly the record's fields. It
  converts nothing, as `row_as` doesn't.
- Tests:
  - every subcommand's minimal command line, plus `--project .` for each of the five commands that take it, is
    parsed and mapped;
  - a scan fails if a `_cmd_*` handler doesn't call `args_as`, or reads `args.` anywhere else in its body.

**D3. Preparing the namespace before mapping.**
- `_resolve_dot_project` sets `args.project_id`, to `None` when `--project` isn't `.`, on every namespace that has
  a `project` attribute. So the key set no longer depends on the value, and the `getattr(..., None)` reads go.
- `_cost_since(days, week, month)` takes values. The synthetic `set_defaults(week=False, month=False)` on
  friction and report memory go, and so do those records' `week`/`month` fields.
- Each `_cmd_*` keeps the signature `(args: argparse.Namespace) -> None`, maps on its first line
  (`a = records.args_as(records.XArgs, args)`), and reads only `a` after that.
- The bare-text route and the path resolution in `main()` are unchanged.

**D4. The parser moves out of `cli.py`.**
- `build_parser(handlers)` moves, unchanged apart from taking the handler for each subcommand as a parameter, into
  a new `session_index/cli_args.py`.
  - That module also holds the argparse `type=` functions (`_positive_days`, `_activity_grouping`). The date-window
    helpers the handlers call (`_activity_date_range`, `_cost_since`) stay in `cli.py`.
  - `cli.SUBCOMMANDS`, which the bare-text route uses, stays in `cli.py`, and a test checks that it equals the
    parser's top-level choices.
  - It uses the script-mode import pattern.
- `main()` calls `build_parser({...})` with its handlers, so `set_defaults(func=…)` and dispatch are unchanged.
- Moving about 200 lines (`build_parser` and the two `type=` functions) out more than pays for the 17 mapping lines. This is the budget that keeps `cli.py` from
  growing (§4.0). If a commit's line count still changes, that's a size-count rewording, regenerated in the same
  commit and listed in the PR.

**D5. A `Config` record, checked once.**
- `session_index/records/settings.py` holds a frozen `Config` with two kinds of field.
  - **Resolved settings:** one per `DEFAULTS` key, with its default or env value applied (`projects_dir`,
    `db_path`, `clients: tuple[str, ...]`, `price_table: dict[str, dict[str, float]]`, …). `get_projects_dir()`
    reads `projects_dir`.
  - **The file's projects keys, as given:**
    - `file_projects_dir: str | None`;
    - `file_projects_dirs: tuple[str, ...] | None`, where a single string becomes a 1-tuple, as it is accepted
      today.

    `get_projects_dirs()` reads these instead of the raw file, so a configured value still takes priority, and
    absent ones still leave `CLAUDE_CONFIG_DIR` and discovery to apply. It tests them with `is not None`, so an
    empty `projects_dirs` list still gives no directories and skips discovery, as today.
- **`load_config()`** is the file's `from_json` plus the env layering. It returns `(Config, problems)`, cached
  together, so a test that resets the cache resets both. `_load_config_file()` stays the raw-read seam.
- **Checking**, by a table of field → checker, so no function lands over the complexity threshold:
  - **The file.** A file that can't be read or decoded (`OSError`, `UnicodeDecodeError`) or parsed, or that isn't
    an object, counts as absent, with one problem line.
  - **Ints and floats.** An int field takes an `int`, and `bool` is rejected. So a fractional
    `"idle_gap_minutes": 15.5`, which works by accident today, falls back to the default, with a problem line. A
    price takes an `int` or `float` (not `bool`), unconverted.
  - **Lists and maps.** Every element of a list or map is checked. A value that fails is ignored as a whole, so
    the default applies. A wrongly typed `projects_dir(s)` counts as absent, so discovery applies.
  - **Env vars** are strings and need no check. A wrong file value is reported even when an env var overrides it.
- `DEFAULTS` becomes a `Config` value. `init_config()` writes it through `to_json()` in today's key order: the
  default `projects_dir` and no `projects_dirs`. It stays, though it has no callers today; it isn't A0d's to
  remove.
- The getters keep their names and return types (`get_clients()` still returns `list[str]`), so callers outside
  `config.py` don't change.

**D6. Who reports config problems.**
- `cli.main()` calls one helper, `config.report_problems()`, after parsing and before `ensure_indexed`'s
  first-run backfill. The helper prints each problem line to stderr, naming the file, for example:

  ```
  sessions: ~/.session-index/config.json: ignoring "clients": expected a list of strings
  ```

  One call keeps `main`'s complexity (14) from crossing the threshold.
- The hook and the legacy entry points don't print them; they fall back silently.
- Valid config prints nothing, so the CLI comparison stays byte-identical.

**D7. The complexity rule.**
- `config.get_project_names` (18) changes only by mechanical retyping: `get_config().get("project_names", {})`
  becomes `get_config().project_names`. Its score may not rise, and it isn't renamed.
- That's the closed list. `cli.main`, `_cmd_stats` and the new code must not cross the threshold.
- Any other function over the threshold that turns out to need changes stops the work, and the question goes back
  to the user.

**D8. Tests change form only.**
- Tests that read `get_config()` as a dict or subscript `DEFAULTS` change to the records. (No test builds a fake
  `Namespace` for a handler today.) Their expected values don't change.
- In-process config tests patch `config.CONFIG_FILE` and `_load_config_file`. `CONFIG_FILE` is computed at import
  time, so setting `HOME` only works in a subprocess.

## Risks / Trade-offs

- **[Output drifts]** The records make explicit defaults that `getattr(args, "x", default)` reads used to hide. →
  The characterization tests, A0c's `--help` captures, and the comparison run after each commit. The comparison
  adds the `--project .` commands.
- **[Projects-dir resolution regresses]** No test covers its precedence today. → Characterization tests come
  first (task 1.1), and `verify-config-resolution` runs after group 1, as §4.0 requires for any change to
  projects-dir resolution.
- **[Stricter config breaks someone's file]** Some values work only by accident: `"clients": "Acme"` iterated as
  characters, `15.5` minutes. → They now fall back with a named stderr line, and the README documents each key's
  type.
- **[Records drift from the parser]** → D2's mapping test fails on any added, renamed or removed option.

## Migration Plan

No DB or CLI change. A valid `config.json` resolves exactly as before. Each commit can be reverted on its own.
