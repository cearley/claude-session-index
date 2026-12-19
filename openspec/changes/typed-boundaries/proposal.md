# Proposal

## Why

After A0c, 914 pyright strict findings remain. Two input boundaries account for a third of them, and neither is
on any later item's list:

- **CLI arguments.** `cli.py` has 267 findings. Its 17 `_cmd_*` handlers take an untyped `args`, and every
  `args.x` read is an unknown type that spreads into the calls it feeds. `argparse.Namespace` returns `Any`, so
  annotating `args` alone would hide the findings instead of fixing them (`docs/TYPES.md`: no `Any`).
- **Config.** `config.py` has 42 findings. `get_config()` returns the merged `config.json`, defaults and env as a
  plain `dict`, and its getters return whatever the file holds. A malformed file isn't handled:
  - `config.json` holding `[]` crashes every `sessions` command that reads a setting, and the hook too (`'list'
    object has no attribute 'items'`), and `{"projects_dir": 5}` crashes in `Path(5)`;
  - a wrongly typed value goes through silently: `"clients": "Acme"` comes back from `get_clients()` as a string,
    and `"idle_gap_minutes": "15"` as text.

A1 adds a config key (`archive_dir`) and CLI flags, and A2–A4 add more. Settling the typed boundary first means
those additions are typed from the start (Phase 4 item A0d, `docs/2026-12-tool-comparison-and-phase-4-roadmap.md`
§4).

## What Changes

1. **Typed CLI arguments.** Each subcommand gets a frozen record of its arguments, global options included. A
   handler maps argparse's namespace to its record once, on its first line, and reads only the record after that.
   The mapping checks that the namespace holds exactly the record's fields, so a renamed or added option fails a
   test. The parser moves into its own module, so `cli.py` doesn't grow.
2. **A typed config.** `config.json`, the defaults and the env vars resolve once into a frozen `Config` record. The
   getters keep their names and signatures and read the record, so callers don't change.
3. **Config input is checked.** A `config.json` that can't be read or parsed, or isn't a JSON object, reads as no
   file. A key whose value has the wrong type is ignored, so its default applies. `sessions` prints one stderr line
   for an unusable file and one per ignored key; the hook stays silent. A valid config resolves exactly as today.
4. **Tooling and docs.** The old-vs-new CLI comparison script moves into `scripts/`. `docs/TYPES.md` gets the
   boundary pattern, and the roadmap gets the A0d entry.

CLI output is unchanged for every valid config. No CLI option, config key or DB change.

## Capabilities

### New Capabilities
- `configuration`: how the CLI and the hook resolve `config.json`, the env vars and the defaults, and what they do
  with a file or value they can't use.

### Modified Capabilities
None. The multi-projects-dir requirements (`projects_dir`, `projects_dirs`, `SESSION_INDEX_PROJECTS`) keep their
behavior.

## Impact

- **Code:** `cli.py` (handlers), a new `cli_args.py` (the parser), `config.py`, and new records under
  `session_index/records/`. Script mode keeps working.
- **Tests:** characterization tests for projects-dir resolution, new tests for the argument and config mapping, a
  test that every subcommand's arguments map, and the config requirement's scenarios. Existing tests change form
  only.
- **Not in scope:**
  - transcript entries: A2 owns `scan_transcript`'s refactor, and the parsing findings go with it;
  - `indexer.main`'s own argparse, used by the legacy `session-index` entry point;
  - the indexer's upsert dict (`docs/TECH-DEBT.md`, `_parse_session`);
  - config keys or CLI flags that don't exist today.
