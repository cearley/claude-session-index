# Design

## Context

See proposal.md for the motivation. Current shapes:

- **Column-only queries.** `recent`, `topics`, `session_header`, `tools_usage`, `skills_usage`,
  `files_usage`, `first_tool_audit` and `memory_report` return `dict(sqlite3.Row)`, one dict per row, with
  columns fixed by their `.sql` text. `tools_usage`, `skills_usage` and `files_usage` each pick one of two queries
  depending on their arguments.
- **Queries with Python-added values.** `search()` adds `snippet`, `matched_in` and `topics`, and `find()` adds
  `topics`. `cost()` adds `cache_hit_rate`, and, with a price table, `estimated_cost` and `unpriced_models`.
- **Error dicts.** `get_context()` and `SessionSearch.stats()` can return `{"error": …}`.
- **Variable-shape queries:**
  - `activity` selects one or two grouping columns, named by the dimension (`day`, `project`).
  - `cost` and `friction` select one grouping column named after `--by`: `project`, `model`, `env` or `day` for
    cost, `project` or `skill` for friction.
  - `cost` also selects `_key`, which Python reads and then deletes.
- **Nested.** `analytics()` returns a nested dict of sections. `estimated_cost` exists only when there's a price
  table. `get_stats()` (through `SessionSearch.stats()`) returns counts plus three name-to-count maps.
- **JSON.** The one JSON output is `sessions activity --format json`, which prints `json.dumps(rows, indent=2)`.
  Its key order is the SELECT's column order.
- **`TranscriptFacts`** is a mutable dataclass whose `models`, `files` and `events` fields are `list[dict]`
  (`docs/TYPES.md`, worked example).
- **Size limits.** `search.py` (756 lines), `cli.py`, `analyzer.py` (644), `indexer.py` (827) and `parsing.py`
  (590) are over pylint's 500-line ceiling. `records.py` starts small, and it splits by area (for example
  `records/search.py`, `records/analytics.py`) before it passes 500 lines. If it splits, re-run the script-mode
  import test. Several functions A0c
  must touch are over complexipy's threshold (D5).

## Goals / Non-Goals

**Goals:**
- Every public query result has a declared type.
- A column rename fails a test.
- CLI output stays byte-identical.
- pyright strict findings fall, and the ratchet records the new floor.

**Non-Goals:**
- New queries, columns or output.
- Typing config dicts.
- Typing the indexer's `backfill_all`/`index_incremental` results or `_parse_session`'s upsert dict, which go with
  their refactors (proposal.md, Impact).
- Changing argparse's help text.

## Decisions (for approval)

**D1. One `records.py` module.**
- All row types live in a new `session_index/records.py`, as `@dataclass(frozen=True, slots=True, kw_only=True)`
  per `docs/TYPES.md`, plus the enums and the row mapping.
- Not alongside each query: `search.py` and `cli.py` are already over the module line ceiling, and the rule is not
  to make them bigger. One module also gives A1–A4 one place to add types.
- `records.py` imports only the stdlib, so the script-mode import fallbacks keep working.

**D2. A checked row mapping, for column records only.**
- A *row record* holds exactly the columns of one query (or one template fill) and nothing else.
- `rows_as(cls, cursor) -> list[cls]` and `row_as(cls, row) -> cls` build one from a `sqlite3.Row`.
- They raise `ValueError` naming the missing and extra columns when the column set isn't exactly the field set.
- Row records have no defaults. Value types aren't converted; the annotations say what SQLite returns.
- Anything Python adds after the query goes on a separate *result record* that wraps the row record (D3).
- A new test (`tests/test_records.py`) runs every covered query on a fresh schema, with each template slot filled
  by each fragment as in `test_sql_slots.py`, and checks `cursor.description` against the row record's fields.
  `cursor.description` is set, with computed-column aliases, even when no rows come back.

**D3. Extras, variable shapes and multi-shape methods.**
- **Extras.** Values Python adds after the query go on a result record that wraps the row record:
  - `search()`: `SearchHit(session=…, snippet, matched_in, topics)`;
  - `find()`: `FoundSession(session=…, topics)`;
  - `cost()`: `CostLine(row=…, cache_hit_rate, estimated_cost, unpriced_models)`. `cache_hit_rate` is always
    computed; `estimated_cost` and `unpriced_models` come only with a price table and are `None` otherwise.
- **`cost` and `friction`.** The grouping column gets one alias, `label`, and `cost`'s `_key` becomes
  `group_key`. The `order_by` fragments that name the old aliases (friction's `project`/`skill`, cost's `day`)
  change to `label`. The `--by` value travels with the result, where the CLI already gets its column header.
- **The shared pricing helper.** `_add_estimated_cost` today serves both `cost()` and `analytics()`'s
  `by_model`/`by_env` rows. It splits into a pure `estimate_costs(per_model_rows, price_table) ->
  (costs, unpriced)` keyed by bucket. `cost()` (task 3.2) and `analytics()` (task 4.1) each call it with their own
  rows, so analytics keeps working between the two commits.
- **`activity`.** The template always selects both dimension columns, and an unselected one is `NULL AS day` or
  `NULL AS project`. So every fill has the same columns, and D2's check stays exact. `GROUP BY` and `ORDER BY` are
  unchanged. `to_json(dims)` writes only the selected dimensions, in the selected order, then the fixed columns
  in today's SELECT order. A reader that relied on a missing key now sees `None`: for example FreshBooks with
  `--by project` reads `r.get("day", "")` today, so it becomes `r.day or ""`. Task 3.3's byte comparison of every
  format covers this.
- **Multi-shape methods.** `tools_usage`, `skills_usage` and `files_usage` each run one of two queries depending on
  the arguments. Each splits into two methods with one return type apiece: a totals query and a per-name or
  per-session query. `cli.py` already branches on those arguments.
- **Error results.** `get_context()` returns `{"error": …}` for a session it can't find. It becomes a tagged union
  `Context | ContextError` (`docs/TYPES.md`), and the CLI prints the same text. `SessionSearch.stats()`'s
  last-resort `{"error": "SessionIndexer not available"}` is unreachable from the package (its import chain always
  finds the indexer) but sits in the script-mode fallback. It becomes `DbStats | StatsUnavailable`, printed as
  today.
- **Alternatives.** One record per `--by` value would mean six types for the CLI to branch on. A `dict` for the
  grouping part would bring back the problem A0c removes.

**D4. Closed string sets: `TextEnum`s that print as their value.**
- On Python 3.12+, `format()` and `str()` of a plain `str, Enum` member give `Class.MEMBER`, not the value. On 3.10
  `format()` gives the value. Several output paths format these values, such as `f"{group:40s}"` and `str(r[c])`,
  so output would change, and also differ by Python version.
- So `records.py` defines `class TextEnum(str, Enum)` with `__str__` and `__format__` that return the value. A test
  checks `str()`, `format()` with a spec, an f-string, `==` with the plain string, and `json.dumps`.
- The enums are `ActivityDim`, `CostGrouping`, `FrictionGrouping`, `ActivityFormat`, and `EventKind` (the 8 kinds
  in `docs/TYPES.md`).
- argparse keeps today's choices in today's order (`choices=[e.value for e in X]`, with members declared in that
  order), and activity's `--by` keeps its `type=_activity_grouping` parser, which now returns a tuple of
  `ActivityDim`. A test captures `--help` and each invalid-choice error before the change and compares after.
- At the DB boundary, code writes `.value` explicitly.

**D5. The complexity rule and mechanical retyping (closed list).**
- **Exempt functions.** Exactly these five functions over the threshold change only because they read the dicts
  A0c removes: `analyzer.format_analytics` (37), `analyzer.extract_exchanges` (37), `analyzer.format_context`
  (25), `cli.format_result` (16), and `parsing.scan_transcript` (78), which builds `TranscriptFacts`.
- **What counts as mechanical retyping.** A0c treats it as **not** extending under roadmap §4.0:
  - replacing `r["x"]` with `r.x`;
  - building a record where a dict was built;
  - converting a list to a tuple;
  - narrowing `X | None` where a key's presence was tested.
- **What's checked, and by whom.**
  - The ratchet checks that each function's complexipy score doesn't rise. It keys on the function's name, so
    none of the five may be renamed in A0c.
  - The reviewer checks that no branch or statement is added beyond what the type change forces.
  - Any other function over the threshold that turns out to need changes stops the work. The question goes back to
    the user; the list isn't extended in place.
- **What stays elsewhere.** The refactors stay with the items TECH-DEBT.md names.
- **Alternative.** Refactor each one first: the `analyzer.py` split plus `scan_transcript`, roughly A1/A2's
  refactor work moved into A0c. Rejected, because it doubles A0c and mixes refactoring with retyping in the same
  functions.

**D6. JSON through `to_json`.**
- Records that reach JSON get `to_json() -> dict[str, object]` with the keys written out in order, and the CLI
  prints `json.dumps([r.to_json(dims) for r in rows], indent=2)`.
- No `dataclasses.asdict`: its key order follows field order, which D3 doesn't fix for `activity`, and it would
  tie JSON keys to Python names.
- `from_json` isn't needed: the package reads no JSON of its own records. Config and hook payloads stay as they
  are.

**D7. Nested results.**
- `analytics()` returns an `Analytics` record with one record or tuple of records per section, and
  `estimated_cost: float | None`.
- `get_stats()` returns a `DbStats` record. Its three maps stay `dict[str, int]`, because they are real maps, and
  `date_range` becomes a `DateRange(earliest: str | None, latest: str | None)` record.
- Where today's code tests key presence (`"estimated_cost" in results`), the record tests `is not None`. The
  characterization tests and the CLI comparison check that the output matches.

**D8. `TranscriptFacts`.**
- It becomes frozen. Its `models`, `files` and `events` fields become `tuple[ModelUsage, ...]`,
  `tuple[FileTouch, ...]` and `tuple[Event, ...]`, and the other `list` fields become tuples.
- `scan_transcript` still builds lists internally and converts once at the end.
- `Event.detail` stays `str | None`, since `_add_event` already stringifies it.
- `indexer.py` reads the record fields where it read dict keys today. Its SQL params don't change.

**D9. Tests compare records, not dicts.**
- Existing tests that assert `== [{"…": …}]` against query results change to build the expected records, or
  compare `to_json()` / `dataclasses.asdict()` output.
- The expected values don't change, only their form. Each such edit is part of the commit that changes the query.

## Risks / Trade-offs

- **[Byte-identical output drifts in a corner case]**, for example `r.get("x") or 0` against a field that is
  `None`, or key presence against `None`. → The 32 CLI characterization tests, plus the A0b-style comparison of
  36 commands on a DB copy, run back to back after each commit.
- **[A query and its record drift apart later]** → D2's column test fails on any rename, addition or removal.
- **[D5's exception becomes a loophole]** → It covers only the type change, and the ratchet fails if a score
  rises. TECH-DEBT.md keeps each refactor's owner.
- **[The size-rule ratchet trips on reformatting]** `r["x"]` → `r.x` can rewrap lines and change a `too-many-*`
  or line-count message. → Regenerate with `--allow-growth` only for rewordings, and show them in the PR, as in
  A0b.
- **[Test churn]** Many tests assert on dicts. → D9: the form changes, the values don't, and the change is
  reviewed per commit.

## Migration Plan

No DB or CLI change, so nothing migrates. Each commit is a `refactor:` that can be reverted on its own.
