# Design

## Context

See proposal.md for the motivation. Current shapes:

- **Transcripts** (read-only survey of the 544 live transcripts in all environments, December 2026, Claude Code
  2.1.112–2.1.353; saved in DOMAIN.md by task 1.1):
  - **Usage:** every real assistant message carries `message.usage` with `input_tokens`,
    `cache_read_input_tokens`, `cache_creation_input_tokens` and `output_tokens`. A message streamed as several
    entries repeats its final usage on each (`parsing._extract_model_usage` already dedups by `message.id`).
  - **Attachments:** from 2.1.322, an `attachment` entry the model is sent carries `rendered`, a list of
    `{content}` blocks holding the exact text, plus `renderedRole`. Its `attachment.type` names it
    (`skill_listing`, `nested_memory`, `instructions`, `deferred_tools_delta`, `hook_additional_context`, …), and
    hook attachments carry `hookEvent` and `hookName`. Attachments without `rendered` on those versions are
    `hook_success` (79,847), `async_hook_response` (36,872), `deferred_tools_record`, `prompt_snapshot`,
    `hook_non_blocking_error`, `command_permissions` and a few rarer ones: bookkeeping the model isn't sent. (Two
    `hook_success` entries do carry `rendered`; the rule keys on `rendered`, not the type, so they count.) No
    transcript before 2.1.322 has `rendered` (the 40 files of 2.1.112–2.1.149).
  - **Request shapes:** from 2.1.322, an `api-request-shape` entry (`shapeHash`, `shape.system` text blocks,
    `shape.tools` full definitions) is written when a request's shape is new, and every `api-request` entry names
    its `shapeHash`. In the session surveyed first (927 turns; the largest has 936), each of the 927 `api-request`
    entries is the last request before the assistant message it produced, though `atis-latch`, `last-prompt`,
    `mode`, `ai-title` and `api-request-route` entries often come in between, and 11 shapes cover them. Query
    sources across all transcripts include `repl_main_thread`, `…:outputStyle:custom` (4,890), `sdk` (2,082) and
    `…:Explanatory`: the system prompt is 7,390 bytes
    throughout, and the tools grow from 13 (36,649 bytes) to 17 (43,926 bytes) as MCP tools load.
  - **Meta user entries** (critic's survey of all 544 files, checked again): `text.classify_user_entry` never reads
    `isMeta`, so a meta entry whose text has no known prefix classifies `REAL`. That covers 302 messages from other
    sessions (`origin`), 65 of the 67 `Stop hook feedback:` entries (keys `hookText`, `hookFeedback`, and
    `hookKinds` on only 8), and 39 skill bodies that carry `sourceToolUseID` but don't start `Base directory for
    this skill:`. Skill bodies otherwise carry `invokedSkill`; compaction summaries carry `isCompactSummary`. Tool results are `tool_result`
    blocks, a string or a list of `text`/`image` blocks; `toolUseResult` beside them is UI data the model isn't
    sent.
  - **Between a request and its response:** 704 rendered `total_tokens_reminder` attachments and 45 queued
    prompts are logged after a turn's `api-request` and before its assistant message. The request didn't contain
    them, so they belong to the next turn.
  - **Other content blocks:** tool results hold 4 `document` blocks (not measured) and 978 `tool_reference` blocks,
    which load deferred tools whose definitions the next shape carries (so the shape diff counts them).
  - **Thinking:** blocks are present but redacted (`display: updates`); their text is near empty, their signatures
    large. Neither is the tokens the model saw.
  - **Sidechains:** no session transcript holds `isSidechain: true` assistant entries; subagents are their own
    files (A2).
  - **Bytes per token:** over 1,330 turn-to-turn context deltas (60 most recent transcripts), measured bytes added
    divided by tokens added had a median of 2.2 (quartiles 1.7–2.5) without thinking signatures, 2.7 with them.
- **Index:** `transcript_scan.scan(entries, patterns)` builds a `records.Snapshots` from `scan_transcript`'s facts
  and `format_shape.observe`'s sightings, for sessions and children alike (A2 D3), and
  `index_writers.write_snapshots(conn, owner, snapshots)` writes it inside the session upsert.
- **Live data also has:** no assistant entry without a message id, 17 `<synthetic>` ones, no message id in two
  files (so resumed and forked sessions don't double-count), 2 of 32,708 tool results without an earlier
  `tool_use`, and 63 turns whose size dropped.
- **Over the limits:** `parsing.py` (571 lines) and `scan_transcript` (78) are not extended. `search.py` (655),
  `cli.py` (698) and `indexer.py` (641) may not grow beyond a registration line. `cli_args.build_parser` is in the
  lint baseline (PLR0915, 129 statements, limit 35), and the ratchet keys that finding by its message, so adding a
  subcommand to it fails `just lint`.

## Goals / Non-Goals

**Goals:**
- Context size per turn is exactly what the transcript's usage says.
- Every byte attributed to a piece is text the model was actually sent, measured before any cleaning.
- What can't be measured is shown as unexplained growth, not spread over the pieces.
- Every existing command prints what it prints today.

**Non-Goals:**
- Measuring thinking or images.
- Knowing what a compaction kept, or which pieces were cached.
- Reading `api-request-blob` entries.
- Advice on what to remove.

## Decisions

### D1: Two new tables, not wider `session_events`

The roadmap suggested adding usage to `session_events`. That table is UC4's ordered log of eight event kinds, which
the `event-log-audit` spec defines and the first-tool audit reads. A turn is one API call, not a transcript entry,
and a footprint piece is every tool result, attachment and reminder: about ten times as many rows as events, most of
which the spec says produce no event. So schema step 18 (`0018_context_footprint.sql`) adds:

```sql
CREATE TABLE session_turns (
    session_id TEXT NOT NULL,          -- a session id or a child key (A2 D1)
    turn INTEGER NOT NULL,             -- 1-based, transcript order
    ts TEXT,
    model TEXT,
    input_tokens INTEGER NOT NULL,
    cache_read_tokens INTEGER NOT NULL,
    cache_creation_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL,
    PRIMARY KEY (session_id, turn),
    FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE  -- inert, as on session_events
);
CREATE TABLE session_footprint (
    session_id TEXT NOT NULL,
    seq INTEGER NOT NULL,              -- 0-based, transcript order
    turn INTEGER NOT NULL,
    kind TEXT NOT NULL,
    name TEXT,
    size INTEGER NOT NULL,             -- UTF-8 bytes (named size, not bytes, the builtin)
    PRIMARY KEY (session_id, seq),
    FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
);
CREATE INDEX idx_footprint_kind_name ON session_footprint(kind, name);
```

Step 18 doesn't defer on a held lock, like steps 16 and 17: a pass that ran without the tables would stamp its
sessions 18 with no footprints.

Both are snapshot tables: `write_snapshots` deletes and re-inserts the owner's rows, as for `session_events`. One
row per piece, not per (turn, kind, name), so the largest piece of a turn needs no extra column. The survey's
largest session gives about 2,000 rows; a few hundred thousand rows in all is small for SQLite.

Context size isn't stored; it is the sum of three stored columns.

### D2: A pure pass beside the scan

`session_index/footprint_shape.py` (part of the parsing boundary, DOMAIN.md invariant 4; imports only `records`,
`text` and the stdlib) has one entry point, `measure(entries) -> records.Footprint`, holding
`turns: tuple[Turn, ...]` and `pieces: tuple[Piece, ...]` (frozen dataclasses in `records/footprint.py`, `kind` a
`TextEnum`, `PieceKind`). `transcript_scan.scan` calls it after `scan_transcript` and puts the result on
`Snapshots.footprint`, the way it adds `sightings`. It builds its own `tool_use_id → name` map rather than taking
one from `scan_transcript`, as `format_shape` does, so neither pass reaches into the other.

### D3: Turns and assignment

One walk in transcript order, holding a pending list of pieces and a "sealed" list:
- an `api-request` entry adds the pending pieces to the sealed list: they are what that request sent. A later request
  before the turn (a retry after an error or interrupt; 122 main-thread requests in live data got no turn) adds its
  own pending pieces to the same list, so nothing is lost. Pieces logged after the last request go to the next
  turn's (a `total_tokens_reminder` or a queued prompt between request and response);
- an assistant entry with `usage`, a model other than `<synthetic>`, and a `message.id` not seen before closes a
  turn: it gets the next number and takes the sealed pieces, or, when no `api-request` came since the last turn
  (transcripts before 2.1.322), the pending ones. An assistant entry without an id but with usage is a turn of its
  own (none in live data). Its own content becomes an `assistant` piece pending for the next request (repeated
  chunks of one message add their blocks to that same piece);
- every other measured thing adds a pending piece;
- pieces left at the end are dropped (spec: nothing after the last turn).

Ordering by `seq` keeps pieces within a turn in transcript order.

### D4: Request shapes

The pass keeps `shapes: dict[shapeHash, shape]` from `api-request-shape` entries and the `shapeHash` of the last
`api-request` seen since the previous turn, of any `querySource`. When a turn closes, its shape is that hash's (none
if there was no request or the hash is unknown). Against the shape of the last turn whose shape was known (a turn
with an unknown shape doesn't reset it) it adds:
- a `system` piece when the system text changed (or for the first shape): the UTF-8 length of its blocks' `text`;
- a `tool_def` piece for each tool whose name is new or whose definition's compact JSON
  (`json.dumps(tool, separators=(",", ":"), ensure_ascii=False)`) differs, sized by that JSON.

These pieces land at the turn being closed, because that request sent them. A shape whose entry is missing (a hash
never defined) adds nothing; the turn's growth stays unexplained.

### D5: Measuring bytes

All sizes are UTF-8 byte lengths of the transcript's own strings:
- `text` blocks: `text`. `tool_use` blocks: `name` plus the compact JSON of `input`.
- `tool_result` blocks: the string, or the `text` of each text block; images add nothing.
- rendered attachments: the `content` of each `rendered` block (a string, or text blocks as above).
- string user content: the string.

Before sizing user text or a tool result, `<system-reminder>…</system-reminder>` blocks are cut out, each becoming a `reminder`
piece named `inline`; the remainder keeps the entry's kind, placed where its first part is, and an empty remainder
adds no piece. The pattern takes tags with attributes (`<system-reminder id="…">`, on both tags, seen in rendered
attachments), which `text.py`'s stripping pattern doesn't; that is harmless for search today, because those tags
appear only in rendered attachments, which search doesn't read. `thinking` blocks are skipped.

### D6: Kinds of user content

Meta user entries are sorted by their fields first, in this order, and only the rest go to the classifier:

| Meta entry field | Kind | Name |
|---|---|---|
| `isCompactSummary` | `compaction` | none |
| `hookText`, `hookKinds` or `hookFeedback` | `hook` | `hookFeedback.event`, else the word before ` hook feedback:` in its text (`hookKinds` holds kinds like `PluginHookText third_party`, not events) |
| `invokedSkill` or `sourceToolUseID` | `skill` | `invokedSkill.name` (it is `{name, path}`), else the skill of the `Skill` call `sourceToolUseID` names, else none |
| `origin` | `other` | none |

Then, for entries that aren't meta or that the first table didn't sort:

| Source | Kind | Name |
|---|---|---|
| `tool_result` block | `mcp_result` if the tool name starts `mcp__`, else `tool_result` | the tool, from `tool_use_id` (none if unknown) |
| entry classified `REAL`, `SLASH_COMMAND` or `INTERRUPT` | `prompt` | none |
| entry classified `SKILL_BODY` | `skill` | none |
| entry classified `COMPACTION_SUMMARY` | `compaction` | none |
| any other `SYSTEM_NOISE` text | `other` | none |
| rendered attachment, type `hook_*` | `hook` | `hookEvent`, else `hookName` |
| rendered attachment, any other type | `reminder` | the attachment type |

`text.classify_user_entry` is reused unchanged for the rest, through a typed `text.entry_kind` beside it (as
`clean_user_text` is), since its own parameter is an untyped `dict`. Footprint therefore disagrees with search on those
meta entries: search still counts them as prompts. That is a pre-existing search bug, recorded in TECH-DEBT.md by
task 7.1 and not fixed here, because fixing it changes search output.

### D7: The estimate is computed when read

Estimated tokens aren't stored: `footprint_bytes_per_token` is read by `sessions footprint`, so changing it needs no
re-index. It is a `Config` field (`float`), checked by a positive-number `_Check` in `records/settings.py`, default
2.5: between the survey's 2.2 (2.15 over all 6,246 deltas in task 1.1's full survey; it counts thinking's tokens
against the measured bytes, so reads low) and 2.7
(which counts signature bytes the model didn't see, so reads high). The ratio is biased low, because the measured deltas include
thinking tokens the bytes don't, so piece estimates run a little high and unexplained growth a little negative.
Columns derived from it carry `~` and the header says they're estimates. A group's or turn's estimate is its total
bytes over the ratio, rounded once, half up (as Rust's `f64::round`, not Python's half-to-even `round`). Unexplained growth is computed from estimates too, so it is labeled the same
way, and left blank on a turn whose size dropped.

### D8: The read side

`session_index/footprint.py` (new, so `search.py` doesn't grow) holds the queries' callers and returns records;
`sql/footprint.sql` (`FootprintSQL`) holds the fixed queries and one template for `--by`, whose group expression
comes from a whitelisted map like the other `--by` maps:

| `--by` | rows | group |
|---|---|---|
| `kind` | all | `kind` |
| `tool` | `kind IN ('tool_result', 'mcp_result')` | `name` |
| `mcp` | `kind = 'mcp_result'` | the server: `substr` of `name` between `mcp__` and the next `__` (a server name containing `__` is cut short; none in live data) |
| `skill`, `reminder`, `hook`, `tool_def` | `kind = '<that>'` | `name` |

The window and automated-session filters come from `search_filters.Filters`, the same conditions `sessions cost`
uses, applied to the owning session. `--agents` fills an `{owner}` slot as A2 D7 does: without it only rows whose `session_id` is a `sessions` row
count; with it a child key's rows count for the session before its `/`. `search.py`'s private `_OWNER` fills move
to `search_filters.py` as a public map, which both modules import, so `search.py` shrinks.

`session_index/footprint_cli.py` (new) prints both forms and is registered in `cli.HANDLERS`. It opens the DB
read-only and never migrates; a DB without `session_turns` reads as having no footprints. Records go in
`records/footprint.py` with a `tests/test_records.py` check per query, as the scan requires.

### D9: Which turns are listed

The largest session has 936 turns, so a line per turn by default is unreadable. The default lists the 20 turns with
the largest growth plus every turn whose context size dropped (compactions and the like), in turn order, and says
how many were left out; `--all` lists every turn. The top pieces section groups by (kind, name), `--top 10`, once
per segment, a segment ending at each drop. A piece counts once, when added, so whole-session totals would mix in
pieces a compaction already dropped; per segment, the list answers "what filled the context before it compacted".
Both forms print a note that pieces count when added, not on every turn that resends them, because otherwise the
system prompt and tool definitions (about 20k tokens resent each turn) read as small next to tool results.

`<session>` and `--by` are mutually exclusive, and each form rejects the other's flags. `--top` has a different
default per form, so the parser defaults it to `None` and the handler picks 10 or 20.

### D10: `build_parser` split first

`cli_args.build_parser` is split into helpers of at most 35 statements each (one per subcommand or small group;
search through agents is about 64 statements and activity through report about 50, so four groups
aren't enough), with no change to the parser, checked by `--help` output and `scripts/cli_compare.sh`. The PLR0915
baseline entry goes away. `footprint` is then added in its own helper.

### D11: Subagents

A child is parsed by the same `scan`, so its footprint is written under its child key with no extra code.
`sessions footprint <id>` resolves only `sessions` rows, like `sessions agents`, so a child's timeline isn't a CLI
form (proposal, not in scope).

## Risks / Trade-offs

- **The `rendered` field and request shapes are recent and undocumented.** If a later Claude Code drops or renames
  them, footprints quietly lose those pieces. The format canary (A5) reports new or vanished entry types and
  fields, and `sessions footprint`'s no-shapes note makes the gap visible per session.
- **The estimate can be off by tens of percent per piece.** JSON-heavy tool output tokenizes differently from prose.
  The context size column is exact, and unexplained growth shows how far the estimates fall short or over.
- **The last `api-request` since the previous turn is assumed to be that turn's request.** True for all 927 in the
  first session surveyed; task 1.1 checks it across every transcript against `api-request-blob`, and a turn with
  no request since the last gets no shape pieces rather than the wrong ones.
- **Row count.** One row per piece adds a few hundred thousand rows; `write_snapshots` already deletes and
  re-inserts per owner, so a re-parse costs about as much as the events table does today.

## Migration Plan

Schema step 18 (not deferred, D1) adds the two tables to an existing DB (and `schema.sql` gets them for a new one). `PARSER_VERSION` 18
re-parses every session and child once on the next pass, from the archive where the source is gone (A1). Nothing
existing is rewritten. Rollback: an older release ignores the two tables.

## Open Questions

None blocking. The default ratio may move after task 1.1 measures it across every transcript; the spec's default
scenario changes with it.
