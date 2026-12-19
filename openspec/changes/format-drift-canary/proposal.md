# Proposal

## Why

Every fact in the index comes from reading Claude Code's transcript format, and nothing in this repo controls
that format. When Claude Code adds a new entry type, renames a field or drops one, the parser doesn't fail. It
just stops counting something. That is how compactions went unseen until F3 (`compact_boundary` replaced
`type:"summary"`) and how built-in slash commands still go unseen today (`system`/`local_command`, DOMAIN.md
§ Ordered event log). The format is moving quickly. A read-only sample of this machine's 537 transcripts (December
2026) found 27 entry types, 8 `system` subtypes, 57 attachment types, 8 content-block kinds and 298 top-level
entry-type/field pairs across 34 Claude Code versions. Each of the last 30 releases introduced up to 13 values
not seen before.

A5 (roadmap `docs/2026-12-tool-comparison-and-phase-4-roadmap.md` § A5, "Suggested order" step 3) turns that drift
into a short list to review, so a format change is caught when it arrives rather than months later in a wrong
count. A1 has just finished, so archived copies of deleted sessions can feed the canary too.

## What Changes

1. **Observations recorded at every parse.** Each time a transcript is parsed, a new pure pass records what shapes
   it holds:
   - entry `type`s;
   - subtypes (`system`'s `subtype`, `attachment`'s `attachment.type`);
   - content-block types in `message.content`, keyed by entry type;
   - field names: top-level ones per entry type, plus the keys of `message` and `message.usage`, the parts of an
     entry the parser reads for model and token counts.

   Each value is keyed by the Claude Code version it was seen in. The values go into a new `format_observations`
   table with their first and last time seen and a sample session ID (the latest session seen with it). That table accumulates: a re-parse widens a
   row's time range, and no re-index or archive prune deletes rows. `scan_transcript` is left alone.
2. **A list of known values in the package.** `session_index/format_known.txt` has one `kind value` line per
   value. It's seeded from today's sample, so the canary reports drift from now on, not the whole existing format.
   A test keeps the file sorted, free of duplicates and limited to valid kinds.
3. **`sessions doctor format`.** It lists every observed value that isn't on the known list and hasn't been
   acknowledged. For each one it shows the kind, the value, the first version and date it was seen, and a sample
   session ID, plus a coverage line: how many of the indexed sessions have been observed. The rest have neither a
   source nor an archive copy, or haven't been re-parsed since upgrading. `--all` also shows acknowledged values. `--ack` marks every listed
   value as reviewed, and `--ack VALUE ...` marks only the named ones. Acknowledgements live in a new
   `format_reviews` table and apply to a value across all versions.
4. **A one-line SessionEnd notice.** After its re-index, the SessionEnd hook prints one line, as a hook
   `systemMessage`, when there are unknown, unacknowledged values it hasn't announced before. The line gives their
   count and points to `sessions doctor format`. Each value is announced once. The hook prints nothing else, and
   any failure on this path stays silent.
5. **Archived copies count.** `PARSER_VERSION` goes from 15 to 16. The first pass after upgrading then re-parses
   every session that has a source or an archive copy (A1's rebuild path parses the copy), so sessions Claude Code
   deletes later are still covered. Today that's the 537 on disk; no session is archive-only yet. The 1,301 with
   neither stay unobserved, and `doctor format` reports the coverage.
6. **Refactors first.** `indexer.py::_parse_session` (complexity 27) is the function A5 has to change, so its
   upsert dict becomes a frozen record first, as `docs/TECH-DEBT.md` asks of whichever item changes it next.
   That removes the `cast`s in the `_upsert_*` writers, which move to their own module. `cli.py`'s table
   printers move out, and `topic_capture.py`'s lazy imports share one helper, so no over-limit module grows
   (design D9's line ledger).

No change to the output of any existing command. One schema step (16) adds two tables. The roadmap's `--ack` and
hook notice are kept as specified.

## Capabilities

### New Capabilities
- `format-canary`: recording which transcript-format values each session holds, the known-value list, the
  `sessions doctor format` report and its acknowledgements, and the SessionEnd notice.

### Modified Capabilities
- `session-indexing`: a parse also records format observations, in the same transaction as the session's rows,
  and they are kept across re-parses, including rebuilds from an archive copy.
- `topic-capture`: SessionEnd may print one notice line after its re-index. Today the hook never prints on
  success.

(`database-schema` doesn't change: its requirements cover how steps run, not which steps exist. A1 added step 15
the same way.)

## Impact

- **Code:**
  - `session_index/format_shape.py` (new, pure, part of the parsing boundary with `parsing.py`): `observe(entries,
    fallback_version, fallback_ts)` returns the sightings for one transcript;
  - `session_index/format_canary.py` (new): it loads the known list, writes observations, builds the
    `doctor format` report, records acknowledgements and produces the hook's notice;
  - `session_index/format_known.txt` (new package data, about 450 lines);
  - `records/format.py` (new): `FormatKind`, `FormatSighting` and the report's row records;
  - `sql/format.sql` (`FormatSQL`) and `sql/migrations/0016_format_observations.sql`, plus `schema.sql`;
  - `indexer.py`: the record refactor, then one call in `_parse_session` and one in the upsert;
  - `session_index/index_writers.py` (new): the snapshot-table writers, moved out of `indexer.py`;
  - `topic_capture.py` (494 lines): one lazy-import helper, then one call after the re-index, so it stays under
    500;
  - `cli_args.py` and `cli.py`: the `doctor format` subcommand, with `cli.py` not growing;
  - `session_index/cli_tables.py` (new): the cost and memory-report table printers, moved out of `cli.py`;
  - `parsing.py`: only the `PARSER_VERSION` bump.

  `parsing.py` (572 lines), `indexer.py` (814) and `cli.py` (865) are over the 500-line limit, and none of them
  grows. `scan_transcript` (78) isn't touched.
- **Data:** at most a few thousand rows here (about 450 values times the versions each was seen in). The first pass
  after upgrading re-parses the 537 sessions on disk once (none is archive-only yet).
- **Not in scope:**
  - values that *disappear* (a known value no longer seen in new versions);
  - fields deeper than `message` and `message.usage`, and tool input or tool-result shapes;
  - subagent transcripts (A2 parses them, and the canary sees them from then on);
  - an exit status that fails when there's unreviewed drift (for CI), and `--json` output;
  - the topic-capture hook's own tail-reader, which keeps its narrow reads.
