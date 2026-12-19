# Proposal

## Why

The query API passes rows around as dicts. Of the public functions in `search.py` and `analyzer.py`, 18 return
`dict` or `list[dict]`, mostly `dict(sqlite3.Row)`, and `cli.py` and `analyzer.py`'s formatters read them by key
(about 180 `r["…"]` / `.get("…")` reads in those two files). Under pyright strict (A0b), each of those reads is an unknown type, and
that spreads: the A0b baseline records 1,643 pyright findings, 1,440 of them `reportUnknown*`. The shape also
maps to Rust as a `HashMap<String, Value>`, not a struct. A1 onward adds tables and queries on top of these APIs,
so the record pattern is settled first (Phase 4 item A0c, `docs/2026-12-tool-comparison-and-phase-4-roadmap.md`
§4, proposed 2026-12-18).

## What Changes

1. **Row types.** Each public query in `search.py` and `analyzer.py` returns frozen dataclasses (`docs/TYPES.md`)
   in place of `dict`/`list[dict]`. Values Python adds after a query (snippets, topics, cost estimates) go on
   wrapper records. Error dicts become tagged unions. Methods that return one of two shapes split in two. One typed mapping turns a `sqlite3.Row` into its dataclass and checks the
   row's columns against the dataclass's fields, so a renamed or added column fails a test instead of becoming
   a silent `KeyError` or a missing field.
2. **Closed sets become enums.** `activity --by` dimensions, `cost --by`, `friction --by`, activity `--format`,
   and `parsing`'s event kinds become `str, Enum`s. argparse still takes and shows the same strings.
3. **Optional sections are explicit.** For example, `analytics()`'s `estimated_cost` exists only with a price
   table; it becomes an `X | None` field.
4. **Output reads the records.** The table, CSV, Markdown, FreshBooks and JSON output read the dataclasses.
   JSON (`activity --format json`) goes through an explicit `to_json`, so key names and order stay exactly as
   they are.
5. **Transcript facts.** `parsing.TranscriptFacts` becomes frozen, and its `models`, `files` and `events`
   lists become `ModelUsage`, `FileTouch` and `Event` records. This is the worked example in `docs/TYPES.md`.
6. **Hook state.** `topic_capture.load_state` returns `{}` for a state file holding valid JSON that isn't an
   object, and catches an unreadable state file's `exists()` error too. Both are deferred from A0b's review
   (`docs/TECH-DEBT.md`).

CLI output doesn't change, byte for byte, and no runtime dependency is added.

## Capabilities

### New Capabilities
None.

### Modified Capabilities
- `topic-capture`: hook input the hook can't use (a malformed payload, or a state file that can't be read or
  isn't a JSON object) is ignored without failing the user's turn, and interrupts still propagate.

## Impact

- **Code:**
  - New `session_index/records.py`, which holds the row types and the row mapping. `search.py`, `cli.py`,
    `analyzer.py`, `indexer.py` and `parsing.py` are already over the 500-line module ceiling, so they don't grow.
  - Call sites in `search.py`, `analyzer.py`, `cli.py`, `parsing.py`, `indexer.py` (the reads of
    `TranscriptFacts`) and `topic_capture.py`.
- **Indexer:** `get_stats` gets a record too, because `SessionSearch.stats()` returns its result.
- **Not touched:** `backfill_all`'s and `index_incremental`'s result dicts, and `_parse_session`'s upsert dict.
  All three functions are over complexipy's threshold. `docs/TECH-DEBT.md` assigns the first two to A1, and
  `_parse_session` to whichever item next changes it, so typing them goes with that refactor. This is a deliberate
  deviation from the roadmap's A0c work list, which names "the indexer's upsert dict". Config dicts
  (`get_config`) also stay as they are.
- **Lint:** pyright findings should fall a long way. The ratchet records the new floor, and no
  `--allow-growth` is expected except for size-message rewordings (see design.md).
- **Tests:**
  - A new test checks every query's columns against its record's fields, on a fresh schema with each
    template slot filled.
  - The topic-capture tests cover the state-file cases.
  - The existing CLI characterization tests, plus an old-vs-new comparison of the same 36 CLI commands
    A0b used on a DB copy, show byte-identical output.
- **Out of scope:** new queries or output, A1–A7, the split-role search open item, and refactoring any function
  over the complexity threshold beyond what D5 in design.md allows.
