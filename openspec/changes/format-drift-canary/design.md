# Design

## Context

See proposal.md for the motivation. Current shapes:

- **Parsing.**
  - `indexer.py::_parse_session` (complexity 27) reads the file, `json.loads` each line into `entries`, calls
    `parsing.scan_transcript(entries, ...)` (78) and builds a plain `dict` that `_upsert_session` and the
    `_upsert_*` writers read with `cast`s. `docs/TECH-DEBT.md` asks whichever item next changes `_parse_session`
    to type that dict as a record first.
  - Under roadmap §4.0, `scan_transcript` gets refactored before anything extends it, and the ledger gives that
    job to A2.
  - `parsing.py` imports only `text.py`, `records` and the stdlib. DOMAIN.md invariant 4 makes it and
    `topic_capture.py`'s tail-reader the only code that knows the transcript format.
  - Every parse path goes through `_parse_session`: the walk (`_index_file`), `sessions index --session`, the
    SessionEnd hook's re-index, and A1's rebuild of an archived row (`_reparse`, inside `transcripts.readable`).
- **The format today** (a read-only sample of the 537 transcripts on this machine, December 2026, versions
  2.1.3–2.1.352):
  - 27 entry types. 22 of them, metadata entries such as `ai-title`, `last-prompt` and `pr-link`, carry no
    `version` field. Every session has at least one entry that does.
  - 8 `system` subtypes and 57 `attachment.type` values.
  - 8 content-block kinds (`assistant:tool_use`, `user:tool_result`, `assistant:thinking`, …).
  - 298 entry-type/top-level-field pairs (195 distinct names), 18 `message` keys and 12 `message.usage` keys.
  - New values per release over the last 30 releases: 0 to 13, most of them fields and attachment types.
- **Live state.** The DB is at schema step 15. Of 1,838 indexed sessions, 537 have a transcript on disk, the
  archive holds copies of 496 of them, and none is archive-only yet ("No source left: 0"). 1,301 have neither a
  source nor a copy (`sessions archive status`).
- **Hooks.**
  - SessionEnd runs cleanup, starts a detached archive copy, writes a final topic, then re-indexes the session
    (`trigger_full_index`).
  - It prints nothing on success, and only error text to stderr.
  - Claude Code's SessionEnd hooks share a short default budget (1.5 s, per the hooks docs), which a slow re-index
    can already exceed. Per the same docs, a SessionEnd hook's output and a JSON `systemMessage` are shown to the
    user only. Task 6.2 checks this live.
- **Sizes.**
  - `parsing.py` (572 lines), `indexer.py` (814) and `cli.py` (865) are over the 500-line limit and may not grow.
  - `topic_capture.py` is at 494.

## Goals / Non-Goals

**Goals:**
- Every parse records the format values its transcript holds, without making parsing impure, extending
  `scan_transcript`, or growing an over-limit module.
- A value is reported until someone reviews it, and is announced at most once.
- Archived copies feed the canary through the existing rebuild path, not a second reader.

**Non-Goals:**
- Telling a harmless new field from a breaking one. The canary only says what's new, and a person decides.
- Changing what the parser extracts. A reviewed value that matters becomes its own roadmap item.
- Flagging disappeared values, deeper fields, or tool input and result shapes (proposal, Not in scope).

## Decisions (for approval)

**D1. What counts as a value: four kinds, as dotted strings.**
- `FormatKind` is a `TextEnum` with four members:

  | Kind | Value | From |
  |---|---|---|
  | `type` | `<type>` | each entry's `type`, or `(missing)` when it isn't a non-empty string |
  | `subtype` | `<type>/<subtype>` | an entry's string `subtype` (today only `system`); for `attachment`, its `attachment.type` |
  | `block` | `<type>:<block type>` | each dict in a list `message.content`, keyed by the entry's type |
  | `field` | `<type>.<key>`, `<type>.message.<key>`, `<type>.message.usage.<key>` | an entry's top-level keys, and the keys of its `message` and `message.usage` dicts |

- Why these: they are the roadmap's four kinds, plus the two dicts the parser reaches into for models, ids,
  content and token counts (`_extract_model_usage`, `_extract_tool_usage`). Renaming a usage key would quietly
  zero `sessions cost`. Attachment types count as subtypes: they're the `attachment` entry's subtype in all but
  name, and A3/A4 will read them (hook output arrives as `hook_success`, `hook_blocking_error`, …).
- Keying fields and blocks by entry type keeps the signal specific: a new field on `assistant` entries matters more
  than one on `api-request`.
- Strings, not structured columns, because the report and the known list only ever compare whole values, and a
  `kind value` line is easy to grep and diff.
- A value longer than 120 characters is cut there. One transcript yields at most 2,000 distinct sightings, and any
  more are dropped. That is a guard against a future format with data-shaped keys. Today's largest transcript
  yields about 400.
- **Alternatives.**
  - Field names without the entry type (195 values): a new key shows up only the first time any type uses it.
  - Every nested key: too much noise, and tool inputs are tool-defined, not format.

**D2. Where observing happens: a separate pure pass in a new module.**
- `session_index/format_shape.py` holds `observe(entries, fallback_version, fallback_ts) ->
  tuple[FormatSighting, ...]`. It imports only `records` and the stdlib, like `parsing.py`, and joins it as the
  parsing boundary. DOMAIN.md invariant 4 names it.
- It's a second loop over the `entries` list `_parse_session` already holds. It collects a dict keyed by `(kind,
  value, version)` with the first and last timestamps seen, and returns it sorted. Each kind gets its own small
  helper, so no function comes near complexipy's threshold.
- **Version.** Each sighting takes the entry's own `version` when it's a non-empty string, the same test
  `parsing._track_session_context` uses (`if version:`). Otherwise it takes `fallback_version`, which is
  `facts.cc_version` (the session's most common version). That puts the 22 metadata types under their session's
  version. A session with no usable version gets `None`, never `""`.
- **Time.** The entry's `timestamp` when it's a non-empty string, else `fallback_ts`, which is `facts.start_time`.
  Both can be `None`, for a transcript with no timestamps.
- `_parse_session` makes one call after `scan_transcript` and stores the result on its record (D9).
- **Alternatives.**
  - Extend `scan_transcript` (78): against §4.0, and `parsing.py` is over the line limit.
  - Refactor `scan_transcript` first: that's A2's refactor. A5 doesn't need it, because it doesn't change
    `scan_transcript`.
  - Observe from the raw lines in the hook or the copier: a second reader of the format, against invariant 4.
- The cost is one more pass over entries already in memory: sets and dict lookups, a few ms for a large
  transcript. Task 3.4 measures the backfill.

**D3. Two tables, schema step 16.**
- `format_observations`:
  - columns: `kind`, `value`, `cc_version` (NULL when unknown), `first_seen` and `last_seen` (ISO timestamps,
    NULL when the transcript has none), and `sample_session_id`, the session with the latest `last_seen`. The
    latest is the transcript least likely to have been rotated away, so `sessions context <sample>` still works;
  - unique on `(kind, value, ifnull(cc_version, ''))`.

  `cc_version` stays a real NULL in the column and `str | None` in Python, with no sentinel (TYPES.md). `observe`
  never yields `""` (D2), so the unique index's `ifnull` can't merge two real versions.
- **The writer** updates first and inserts when no row matched. It stays atomic because it runs inside the session
  upsert's write transaction (D8). SQLite's two-argument `min`/`max` return NULL when either argument is NULL, so
  the UPDATE spells each widening out, never letting a NULL time overwrite a real one:

  ```sql
  UPDATE format_observations SET
    first_seen = CASE WHEN :first IS NULL THEN first_seen
                      WHEN first_seen IS NULL OR :first < first_seen THEN :first ELSE first_seen END,
    sample_session_id = CASE WHEN :last IS NOT NULL AND (last_seen IS NULL OR :last >= last_seen)
                             THEN :session ELSE sample_session_id END,
    last_seen = CASE WHEN :last IS NULL THEN last_seen
                     WHEN last_seen IS NULL OR :last > last_seen THEN :last ELSE last_seen END
  WHERE kind = :kind AND value = :value AND ifnull(cc_version, '') = ifnull(:version, '');
  ```

  SQLite evaluates every right-hand side against the old row, so the sample check sees the old `last_seen`.
  Times compare as ISO strings, which is how every other table compares them.
- `format_reviews`: `kind`, `value` (PK together), `notified_at`, `acked_at`, both NULL until set.
- **Lifecycle**: a fifth kind for DOMAIN.md invariant 3, *accumulating*. A re-parse only widens a row: it lowers
  `first_seen`, raises `last_seen`, and moves `sample_session_id` to the session with the latest sighting. No re-index, archive
  prune or session deletion removes a row. History of what the format held is the point, and it can't be rebuilt
  for sessions whose files are gone. `format_reviews` rows are written only by `--ack` and the notice.
- No foreign key to `sessions`, like `archive_files`.
- **Step 16 doesn't defer on a held lock**, unlike steps 14 and 15: a pass that ran without the tables would stamp
  its sessions parser version 16 with nothing observed, and they'd never be observed. A writer that can't get the
  lock within the busy timeout (5 s) fails its connect and the next pass migrates, as for steps 1-13.
- The SQL goes in `sql/format.sql` (`FormatSQL`). Rows map to frozen records in `records/format.py` and are
  checked by `tests/test_records.py`.
- **Alternatives.**
  - One table holding the ack per version row: an acked value would come back with each new Claude Code version.
  - Snapshot lifecycle (delete and reinsert per session): history would be lost with every deleted transcript.

**D4. The known list: `session_index/format_known.txt`, package data.**
- One `kind value` line per value, sorted, with `#` comments allowed. `pyproject.toml`'s package data gains the
  file. `format_canary` loads it once by path next to its own file, which works in script mode too.
- **Seeded** from the live transcripts (about 450 lines, since `message.<key>` is per entry type). The seed is
  made by running `format_shape.observe` itself over a read-only walk, from a throwaway script outside the repo,
  so the seed and the canary can't disagree about what a value is. The diff is reviewed in the implementation PR.
  A known value means the format as of the latest version seen has been looked at. Drift is measured from there.
- **Kept honest by tests:**
  - the file is sorted, has no duplicates, and uses only valid kinds;
  - every value the test fixtures produce is known, except in the drift fixture. Values only synthetic fixtures
    produce go in a test-side allowlist, never in the shipped list, where they could hide real drift.
- Adding a value later is a one-line edit, normally made in the same PR as any parser change it prompts.
- A value is **unknown** when it's observed, not on the list, and not acknowledged. That is computed in Python,
  because the list isn't in the DB.
- **Alternatives.**
  - A Python frozenset: about 450 lines of code-shaped data, and noisier diffs.
  - Keeping the list in the DB: then it couldn't ship with a release or be reviewed in a PR.

**D5. `sessions doctor format`, and how unknown types group their parts.**
- A new `doctor` command group (subcommand required, like `archive`) with one subcommand, `format`.
- **Output** (no drift):

  ```
  No format drift: every observed value is known or acknowledged.
  Observed 537 of 1,838 indexed sessions (the rest have no source or archive copy, or weren't re-indexed since upgrading).
  ```

  With drift:

  ```
  Format drift: 2 values are not in the known list.
  Observed 537 of 1,838 indexed sessions (...).

  KIND     VALUE                              FIRST SEEN  VERSION  SAMPLE
  type     tool-sandbox (+14 fields, 1 block) 2026-12-19  2.1.353  a5b111c6
  field    assistant.message.usage.foo        2026-12-18  2.1.352  0c1d2e3f

  Look at a sample with `sessions context <sample>`, then mark them reviewed: sessions doctor format --ack
  ```

  - FIRST SEEN is the earliest `first_seen` date across versions, and SAMPLE comes from the version row with the
    latest `last_seen`.
  - VERSION is the lowest version the value was seen in. Versions are compared as dotted integers, with
    non-numeric versions last and `None` printed as `?`.
  - SAMPLE is the 8-character id prefix other commands print.
  - Rows are ordered by first-seen date, then kind, then value.
- **Grouping.** The subtypes, blocks and fields of an unknown type are shown as a count on that type's row, not
  as rows of their own. A new entry type is one decision, not twenty.
- **"Observed"** counts sessions with `parser_version >= 16`, the version that started recording. The tables don't
  store per-session coverage, and adding it would mean a snapshot table only for this line.
- **`--all`** adds acknowledged values, with an ACKED column.
- **`--ack`** (`nargs='*'`, so `None` when absent and `()` when bare). One rule for both forms: acknowledging a
  row acknowledges everything that row shows. For a type's row, that's the type and every subtype, block and
  field observed under it at that moment.
  - Bare: acknowledges every row listed.
  - With values: acknowledges exactly the named rows. A name matches a row's value alone when that's
    unambiguous, otherwise it's given as `kind:value`.

  If a named value isn't a listed row, the command prints an error naming it, exits 1, and acknowledges nothing.
  Otherwise it prints each acknowledged row (`Acknowledged: type tool-sandbox (+14 fields, 1 block)`) and then
  `Acknowledged N values.`. Bare `--ack` recomputes the list under its write lock, so a value recorded after the
  user's last listing may be included, and printing the rows makes that visible.

  A field first recorded under an acknowledged type later is still reported, because only the parts that existed
  at ack time were acknowledged.
- **Routing.** `"doctor"` joins `cli.SUBCOMMANDS`, so `sessions doctor format` isn't taken as a bare-text search.
  As with `archive`, a bare search that starts with the word `doctor` now needs `sessions search doctor …`.
  README says so.
- **Read and write rules**, as for `archive status` and `verify`:
  - `doctor format` itself never migrates;
  - the listing opens the DB read-only;
  - `--ack` opens it `mode=rw` under `BEGIN IMMEDIATE`;
  - without the tables (a DB no writer has migrated to step 16), the listing prints `No format observations yet:
    run \`sessions index\`.` and exits 0, and `--ack` prints the same and exits 1.

  Like every subcommand, `doctor` goes through `cli.main`'s first-run rule (session-indexing, "First run indexes
  the resolved projects directories"). A missing or empty DB is backfilled before the handler runs, and that
  backfill is a writer, so it migrates. `doctor` isn't exempted, because `archive` isn't either and the rule says
  "any subcommand". The tests run through `cli.main`, not just the handler.
- Arguments go in a frozen `DoctorFormatArgs` (`records/args.py`), checked by `tests/test_cli_arg_records.py`.
  `--ack` values become `tuple[str, ...] | None`.
- The report's logic lives in `format_canary.py`. `cli.py` gets one thin `_cmd_doctor_format`.
- **Alternatives.**
  - `sessions format`: the roadmap names `doctor`, which also leaves room for later health checks.
  - Exit 1 when drift exists: a CI-style gate nobody runs yet (proposal, Not in scope).

**D6. The SessionEnd notice.**
- After `trigger_full_index`, `handle_session_end` calls `format_canary.announce(config.get_db_path())`. Like
  the re-index, it runs only when the transcript was found (the handler returns early otherwise). A value from a
  session whose transcript wasn't found is announced by the next SessionEnd that finds its own.
- The import is lazy, so other events don't load the module. `topic_capture.py` has three lazy sibling imports
  with the script-mode fallback: `trigger_full_index`'s indexer, `start_archive_copy`'s `archive_spawn`, and now
  this one. Group 0 folds them into one `_sibling(name)` helper using `importlib`, which saves more lines than the
  call adds (ledger in D9).
- `announce`:
  - opens its own connection with a 100 ms busy timeout. The shared `sql.connect` waits 5 s, longer than
    SessionEnd's whole 1.5 s budget;
  - opens the DB `mode=rw` only if it exists and has both tables, so it never creates or migrates;
  - under `BEGIN IMMEDIATE`, finds the unknown values (D4, grouped as in D5) whose review row has no
    `notified_at`, and stamps `notified_at` on them (the parts under a grouped type too);
  - commits, then prints exactly one line to stdout as `{"systemMessage": "..."}`.

  The text is `session-index: 2 new Claude Code transcript format values (first in 2.1.353). See: sessions
  doctor format`.
- With nothing to announce it prints nothing. It catches every `Exception`, and a busy DB counts as one, so any
  failure prints nothing and leaves the stamps unset. The next SessionEnd tries again.
- It runs after the re-index, so this session's own new values are included. If the hook's time budget cuts it
  off first, the values stay unannounced and the next SessionEnd announces them.
- It isn't tied to the ending session: any unannounced value counts, including ones the LaunchAgent recorded.
- Announced once: an announced but unacknowledged value stays in `doctor format` and isn't announced again.
- Neither `sessions index` nor the LaunchAgent prints a notice. Their output is unchanged.
- **Alternatives.**
  - Plain text on stderr: the docs say SessionEnd stderr is shown too. `systemMessage` is the channel the docs
    name for a notice to the user. If task 6.2's live check shows it isn't visible on `/exit` or `/clear`, the
    fallback is one plain line on stderr, with the same spec scenario. If neither is visible on either, the
    roadmap's "reported by the hook" can't be met from SessionEnd. The work then stops at 6.2 and the user
    decides, for example between moving the notice to SessionStart or dropping it. It isn't redesigned silently.
  - Announce on every SessionEnd until acknowledged: a nag. Once is what the roadmap asks.
  - Remember announcements in the hook's state file: a second store, written without a lock against concurrent
    hooks.

**D7. How archived copies feed the canary: a `PARSER_VERSION` bump through A1's rebuild.**
- `PARSER_VERSION` goes 15 → 16. Then:
  - the walk re-parses every transcript on disk;
  - `_rebuild_archived` re-parses every row due by parser version whose transcript is gone but has a copy.
    `transcripts.readable` decompresses the copy to a temp `<session_id>.jsonl`, so `_parse_session` and
    `observe` see the original session id.

  No new reader, and no gzip knowledge outside the archive modules.
- The bump re-derives every other table too. `scan_transcript` doesn't change, so those rows come out the same
  (A1's forced-rebuild equality test covers the copy path).
- Sidecar subagent transcripts aren't parsed today, so they aren't observed. A2 will parse them through the same
  call.
- **Alternatives.**
  - An observe-only pass that reads copies without a re-parse: a second parse path to keep in step.
  - A separate "observed" stamp: a column that only ever equals `parser_version >= 16`.

**D8. Errors and transactions.**
- `format_canary.record(conn, session_id, sightings)` runs inside `_upsert_session`'s transaction, before its
  commit, inside a `SAVEPOINT`:
  - a failing session upsert rolls back everything, observations included, so they never outlive their rows;
  - a failing observation write (an `sqlite3.Error`) rolls back to the savepoint only. It prints one
    `Format observations skipped for <id>: <error>` line to stderr, and the session's rows still commit.

  The canary is a diagnostic, so a fault in it mustn't stop a session being indexed, or error on every pass.
- `observe` doesn't catch errors, like `scan_transcript`: a bug surfaces in tests rather than as missing rows.
  Non-dict entries and malformed values (a non-string `type`, a non-dict `message`) are part of the format and
  are handled, not raised.

**D9. Refactors first (group 0).**
- `_parse_session` returns `ParsedSession | None`, a frozen record in `records/transcript.py` with one field per
  key its dict has today. `_upsert_session` and the `_upsert_*` writers read attributes, and their `cast`s go.
  `_reparse`'s `{**data, "file_path": ...}` becomes `dataclasses.replace`.
- The `topics` value, today a list of fixed-key dicts, becomes a tuple of a frozen `SummaryTopic` record (TYPES.md:
  no fixed-key dicts in APIs). It isn't called `TopicEntry`, because `records.search.TopicEntry` already exists.
- Eight test modules call `_parse_session()`. Six of them index its result as a dict and switch to attributes:
  `test_assistant_text_search`, `test_automated_sessions`, `test_client_detection`, `test_files_touched`,
  `test_machine_and_tags` and `test_project_entity`.
- The baseline rewrite uses `--allow-growth`, only for the two size-message rewordings this shrink causes
  (indexer.py's branch count and line count). Every other change is a removal.
- The record alone roughly breaks even on lines, so group 0 also moves the four snapshot writers
  (`_upsert_session_content`, `_files`, `_activity`, `_events`, indexer.py:604–646, about 43 lines) into
  `session_index/index_writers.py`, as functions of `(conn, parsed)`. `_upsert_session` calls them there.
- No behavior change, and the comparison stays IDENTICAL. `_parse_session`'s complexity must not rise.
- `cli.py`'s two table printers, `_print_cost_table` and `_print_memory_report` (44 lines), move unchanged into
  `session_index/cli_tables.py`.
- `topic_capture.py`'s three lazy imports become one `_sibling(name)` helper (D6).
- **Line ledger** (each over-limit file ends no longer than today):

  | File | Today | Group 0/1 | Groups 3–5 add | End |
  |---|---|---|---|---|
  | `indexer.py` | 814 | about −40 (writers out, `cast` import out, `dataclasses` in) | about +5 (2 imports × 2 branches, the `observe` call; `record` goes in `index_writers.py`) | about 779 |
  | `cli.py` | 865 | about −44 (printers out, one import in) | about +12 (`SUBCOMMANDS` entry, handler, `HANDLERS` entry, imports) | about 833 |
  | `topic_capture.py` | 494 | about −8 (`_sibling` helper replaces two try/except imports) | about +2 (the `announce` call) | about 488 |
  | `parsing.py` | 572 | 0 | 0 (the version bump edits one line) | 572 |

  Task 0/1/5 checks re-measure these. A file that would end above today's count stops the work, and goes back to
  the user.
- **Alternatives.**
  - Leave the dict and add a key: against the ledger's rule for `_parse_session`.
  - Let `cli.py` grow by 10 lines: against §4.0's rule that over-limit modules don't grow.

## Risks / Trade-offs

- **[Noise]** Up to 13 new values in one release, mostly fields and attachment types. → Grouping under unknown
  types (D5), one bare `--ack`, and one notice per batch (D6). If it proves too noisy, attachment types or
  non-parser entry types can drop out of D1 in a later change without a migration. Dropping a kind only means
  ignoring its rows.
- **[A notice the user never sees]** The UI may be closing at `/exit`, and the stamp is set before the line is
  printed. → `doctor format` stays the record, and nothing is acknowledged by being announced. Task 6.2 checks
  `/exit` and `/clear` live.
- **[The hook's time budget]** The re-index can use up SessionEnd's budget before the notice runs. → The notice is
  one small query, and an unannounced value carries over to the next SessionEnd.
- **[The first pass after upgrading is slower]** It re-parses the 537 sessions on disk; no copy is archive-only
  yet, so none is decompressed today. → Once only. Task 3.4 measures it on a copy of the live DB.
- **[A seed that hides real drift]** Whatever was already odd in 2.1.352 is "known". → That's the stated baseline.
  The seed diff is reviewed, and DOMAIN.md's known gaps (such as `system/local_command`) stay listed there.
- **[Data-shaped keys]** A future format keyed by ids would flood the table. → The 120-character cut and the
  2,000-per-transcript cap (D1), and the report would show the flood plainly.
- **[Version strings that don't parse]** → Sorted last, printed as-is, never an error.
- **[The table only grows]** At most (values × versions) rows, a few thousand today and about 15 a release. →
  Accepted. No pruning in this change.

## Migration Plan

- Schema step 16 adds both tables, and `schema.sql` gains them for new DBs. Only writers migrate.
- `doctor format` works, with its "no observations yet" message, on a DB without the tables.
- The first index pass after upgrading re-parses (PARSER_VERSION 16) and fills `format_observations`.
- Reverting the code leaves two unused tables, which are safe to drop. Rows stamped 16 are re-parsed by nothing
  older, which is harmless because the parse output is unchanged.
