# Tech debt ledger

Durable record for Phase P0 (`.omc/plans/session-roadmap-p0-refactor.md`), the
refactor done before resuming the roadmap at Phase P1
(`.omc/plans/session-roadmap-remaining.md`). Created in Step 0 so it exists
from the start of P0, not as an afterthought (committed, unlike
`.omc/plans/`, so it survives across sessions/machines).

## Complexipy: before/after

Pinned `complexipy@9.0.0`, run as `uvx complexipy@9.0.0 session_index/`.
"Before" is the baseline captured at the start of P0 (2026-12-13, commit
`old-history`). The two functions in **bold** are P0's actual targets — the ones
every remaining roadmap item (N4, N7, N8, N9) would otherwise have kept
adding branches to.

| Function | Before | After Step 1 | After Step 2 | After Step 3 |
|---|---|---|---|---|
| **`cli.py::main`** | 165 | 13 | 13 | — |
| **`indexer.py::SessionIndexer._parse_session`** | 108 | — | 27 | — |
| `search.py::main` (legacy CLI) | 106 | — | 106 | deleted (collapsed into `cli.main`) |
| `analyzer.py::format_analytics` | 41 | — | 41 | deferred (see below) |
| `analyzer.py::extract_exchanges` | 37 | — | 37 | deferred (see below) |
| `indexer.py::SessionIndexer.backfill_all` | 24 | — | 24 | — |
| `indexer.py::SessionIndexer.index_incremental` | 24 | — | 24 | — |
| `analyzer.py::format_context` | 25 | — | 25 | deferred (see below) |
| `search.py::find` | 20 | — | 20 | 20 (stays in `search.py`); 1 after A0 step 3 |
| `config.py::get_project_names` | 18 | — | 18 | deferred (see below) |
| `cli.py::format_result` (was `search.py`) | 16 | — | 16 | 16 (moved, unchanged) |
| `session_index/parsing.py::scan_transcript` (new) | n/a | — | 78 | — |

**A0 step 3** (2026-12-18, Phase 4): `search.py::find` drops from 19
(20 at P0's baseline) to 1. Its WHERE-building moved into `search.Filters` (now `search_filters.Filters`, A2 group 0)
(chained, one whitelisted condition per call) and its SELECT into
`sql/search.sql`. On the same pass: `cost` 9 → 5, `activity` 8 → 1,
`friction` 4 → 1, `first_tool_audit` 5 → 1, `memory_report` 3 → 0, `search`
11 → 10. `analyzer.py::analytics` goes 8 → 9 because `_analytics_filters`
(5) is now inlined as one `Filters` chain.

**A2 group 0** (2026-12-20, Phase 4, `refactor:`): `_parse_session` drops from 24 to 2 and leaves the list. Its
read and scan moved to `transcript_scan.py` (`read_entries` 4, `scan` 1), which a subagent parse shares, and its
client detection to `_detect_client` (7). `cli.py::format_result` drops from 16 to 7, its metadata line moved to
`_meta_parts` (5). Both leave `lint-baseline.json`'s complexipy list. `scan_transcript` (78) is still not touched.

**A1 group 0** (2026-12-19, Phase 4, `refactor:` commit `old-history`):
`backfill_all` drops from 24 to 8 and `index_incremental` from 24 to 1.
Both are now loops over `_session_files()` (the walk, 12) and
`_index_file()` (the per-file step, 3), with their stats keys and messages
unchanged; the archive sweep plugs into `_index_file`.

`backfill_all`/`index_incremental` and `search.py::find` were over
complexipy's default threshold but were never in scope for P0 (not named in
the plan's four steps); listed here for visibility, not as P0 work.

**Step 1 landed** (2026-12-13): `cli.py`'s dispatch is now 13 `_cmd_x(args)`
functions (plus `_print_search_context`, pulled out of `_cmd_search` for the
same reason) registered via `sub.set_defaults(func=_cmd_x)`. Every function in
`cli.py` now passes complexipy; `main`'s own complexity is 13, almost entirely
the argparse setup (still flagged by ruff's unrelated `too-many-statements`
check at 105, down from 323 -- that's a statement-count rule, not
complexipy's cognitive-complexity score). `search.py::main` (the legacy CLI,
Step 3's target) is untouched and still at 106.

**Step 2 landed** (2026-12-13, Commits A-D): `session_index/parsing.py` now
owns the single-pass per-entry extraction `_parse_session` used to inline --
`scan_transcript(entries, idle_gap_minutes) -> TranscriptFacts`, importing
only `text.py` and the stdlib. `_parse_session` drops from 108 to 27: it's
now file I/O, client/project-identity resolution (config-dependent, stays
indexer-side), `is_automated_session`'s check, and building the dict
`_upsert_session` writes from `facts.*`. `scan_transcript` itself scores 78
-- still over threshold, and left that way on purpose: the plan's explicit
design was one pass with one error boundary, not a number to chase, and
each of the narrower helper functions it calls (`_extract_tool_usage`,
`_resolve_model`, `_compute_activity_by_day`, etc.) already scores low
checked individually (see `uvx complexipy@9.0.0 session_index/parsing.py`
for the per-function breakdown). Commit D additionally narrowed
`_parse_session`'s `try` to the file-read only -- a bug inside
`scan_transcript` now propagates instead of being silently caught and
logged as "file failed to parse" -- and bumped `PARSER_VERSION` 11 -> 12
since that's an intentional, scoped behavior change. Acceptance check: a
stub N7 event-extraction addition only touches `parsing.py` (a new
`_extract_n7_events` helper + a `TranscriptFacts` field) plus a schema/
upsert change in `indexer.py` -- `_parse_session`'s control flow doesn't
move.

**Step 3 landed** (2026-12-13, two commits): `session-search`/`session-analyze`
now resolve to `session_index.cli:main` in `pyproject.toml` -- the same
commands, flags, and output as `sessions`, not their old standalone argparse
CLIs (confirmed via grep that `skills/`, `hooks/`, and `launchagent/` depend
on neither CLI's actual flags; `skills/session-index/SKILL.md` has one
informational mention only). `_env_label`, `_format_snippet_line`,
`format_result`, and `_resume_command` moved from `search.py` into `cli.py`
(their only remaining callers); `session_index.search:main` and
`session_index.analyzer:main` -- now unreferenced by anything -- are deleted.
(A1 later moved `_env_label` and `_resume_command`, with the
`_format_resume_*` helpers, out of `cli.py` into `resume.py` as `env_label`,
`resume_command` and `format_resume_*`.)
`search.py` holds only `SessionSearch` and its private SQL helpers;
`analyzer.py` holds only its two capabilities (context retrieval, analytics)
as plain functions. `indexer.py::main()` is untouched, per the plan's
explicit scope note below. This is the last step of Phase P0.

## Complexity plan: who refactors what (A0b, 2026-12-18)

Every function over complexipy's threshold (15) is recorded in `lint-baseline.json`, and `just lint` fails if
its score rises. Under the roadmap's "refactor before you extend" ground rule (§4.0), the item that next
changes one of these functions refactors it first, in its own `refactor:` commit with CLI output
unchanged. Scores are from `complexipy@9.0.0` at A0b.

A ratchet quirk (D1): size-rule messages carry their counts, such as `Too many branches (15 > 8)`. So a
refactor that only shrinks one, to `(14 > 8)`, shows up as a new key, and `just lint` fails until the
baseline is regenerated with `just lint-baseline --allow-growth`. The diff shows the old key going and the
smaller one arriving. A lower complexipy score needs no flag, because complexipy is compared by score.

| Function | Score | Refactored by | Why then |
|---|---|---|---|
| `parsing.py::scan_transcript` | 78 | A2 | Subagent transcripts add per-entry extraction here. |
| `analyzer.py::extract_exchanges` | 37 | A2 | Split `analyzer.py` into its two responsibilities (see Deferred below). A1 didn't touch it: `get_context` wraps its call in `transcripts.readable`, which hands it a plain file. |
| `analyzer.py::format_analytics` | 37 | A2 | Same `analyzer.py` split. |
| `indexer.py::SessionIndexer._parse_session` | 27 | A5, first | Done in A5 group 0: its upsert dict is now the frozen `ParsedSession` record (27 → 24), the writers' `cast`s are gone, and the snapshot writers moved to `index_writers.py` (`indexer.py` 814 → 723 lines). Still over the threshold; the next item that changes it splits client detection and FTS assembly out. |
| `analyzer.py::format_context` | 25 | A2 | Same `analyzer.py` split. |
| `indexer.py::SessionIndexer.backfill_all` | 24 | A1, first | Done in A1 group 0: 24 → 8. |
| `indexer.py::SessionIndexer.index_incremental` | 24 | A1, first | Done in A1 group 0: 24 → 1. |
| `config.py::get_project_names` | 18 | whichever item next changes it | |
| `topic_capture.py::prune_stale` | 18 | whichever item next changes it | |
| `cli.py::format_result` | 16 | whichever item next changes it | |

## Key decisions from this phase

- Legacy standalone CLIs (`session-search`, `session-analyze`) collapse into
  `cli.main` rather than gaining a new `format.py` — `_env_label`,
  `_resume_command`, `format_result` move into `cli.py`, which already holds
  the rest of the output-formatting helpers (`_print_activity*`). (A1 moved
  the resume card and `_env_label` on into `resume.py`, so the new `archive`
  handlers fit without `cli.py` growing.)
- `session_index/parsing.py` is the sole parsing boundary extracted out of
  `indexer.py` for P0 — `is_automated_session` stays indexer-side (mixes
  transcript facts with the `exclude_projects` config policy, not a pure
  parsing fact).
- No package split (`cli/`, `indexer/` as directories) — one new
  well-named module (`parsing.py`) over a deep hierarchy. Considered and
  rejected for now.
- `cli.py`'s dispatch flattens to one `_cmd_x(args)` function per subcommand,
  registered via `sub.set_defaults(func=_cmd_x)` next to its own
  `add_parser(...)` call — not a separate `COMMANDS` dict kept in sync by
  hand.

## Deferred (not fixed this phase, tracked here)

| Item | Why deferred |
|---|---|
| `analyzer.py`: `format_analytics`, `extract_exchanges`, `format_context` | Now A2's (see the table above). Out of scope per the plan's Step 3 notes — when tackled, split `analyzer.py` along its actual two responsibilities (reading transcripts for display vs. running SQL analytics + formatting them), not function-by-function by complexity score. |
| `config.py::get_project_names` | Not named in any P0 step. |
| ~~`analyzer.extract_exchanges`/`last_messages` as a *third* raw-JSONL reader~~ | Done in A1: DOMAIN.md invariant 4 now names the two display readers, `analyzer.extract_exchanges` (through `get_context`) and `resume.last_messages` (moved from `analyzer.py`), and notes that the archive adds none. |
| `indexer.py::main()` (the `session-index` entry point) | Explicitly out of scope per the plan: not in complexipy's failure list, and serves direct indexer control (`--backfill`, `--incremental`, single-session re-index, `--stats`) that `sessions index` doesn't fully overlap with. |
| Complexipy threshold check in CI/lint-delta | Done locally in A0b: `just lint` ratchets complexipy scores against `lint-baseline.json`. CI doesn't run it yet. |

## Open items to revisit

Known gaps that were deliberately left unfixed and still need a decision.
Keep each entry until it ships or is explicitly dropped.

### Search terms split between prompt and reply don't match

- **Status:** open, deferred at the 2026-12-18 spec-gap triage
  (`openspec/changes/archive/2026-12-18-baseline-v1-specs/proposal.md`,
  "Gaps noted while writing"). Every other gap from that list has shipped
  (PRs #4-#11).
- **Behavior:** `sessions "<a> <b>"` matches a session only if one role's
  text (your prompts, Claude's replies, or compaction summaries) contains
  every term. If `a` appears only in your prompt and `b` only in Claude's
  reply, the session is not found. The spec currently records this as
  intended: `openspec/specs/session-search/spec.md`, scenario "Terms split
  across roles" (still marked untested).
- **Cause:** the FTS5 table `session_content` holds one row per
  (session, role) (`SessionIndexer._ensure_session_content_table`, `indexer.py`), and
  FTS5 matches all terms within a single row.
- **Why deferred:** fixing it means redesigning the FTS layout, not a
  small patch. Options to weigh:
  - an extra combined row per session holding every role's text, used when
    no `--mine`/`--claude` role filter is given;
  - a per-term query per role, intersected by session in SQL;
  - accepting the limit, and documenting it in README/SKILL.md.
  Each affects index size, ranking/snippets (which role "matched"), and
  needs a `PARSER_VERSION` bump or an FTS rebuild.
- **Next step:** open an OpenSpec change (`session-search` delta that
  replaces the "Terms split across roles" scenario), decide the design, and
  implement test-first.

### A1 archive follow-ups (from review)

- **Status:** open, found in the code reviews of the A1 change
  (`openspec/changes/archive/2026-12-19-compressed-raw-archive/`). None loses data; each is a
  cost or an edge case left for later.
- **Each sweep lists the project's whole archive folder.**
  `archive._clean` runs `os.listdir` on `<archive_dir>/<env>-<hash8>/<project-dir>/`
  for every session it sweeps, to find stale temp files. That folder holds
  every session's copy in the project, so the cleanup is O(sessions²) per
  project per pass. Cheap at today's sizes; a fix would list the folder
  once per project per pass, or match only the session's own temp names.
- **`fsync` isn't `F_FULLFSYNC` on macOS.** `archive.py` and
  `archive_store.fsync_dir` call `os.fsync`, which on macOS doesn't flush
  the drive's write cache, so a power loss can still lose a copy that was
  reported landed. `fcntl.F_FULLFSYNC` would close that, at a cost per copy.
- **A hook can create an empty DB through `write_topic_db`** (pre-existing,
  not A1's). `topic_capture.write_topic_db` connects to the configured DB
  path without `mode=rw`, so a hook firing before any index pass creates an
  empty `sessions.db`. The archive's copier opens `mode=rw` and never does.
- **`verify --repair` counts a repair when a concurrent copier changed the
  row.** `archive_admin._repair` counts a flagged copy as repaired whenever
  its row differs afterwards, which a pass or a hook landing a copy at the
  same time also causes. The count can be high by those; the copy is fresh
  either way.
- **Sidecar-only rows are never prune candidates.** `prune_candidates`
  groups transcript rows only (`WHERE a.is_transcript`), so a session whose
  archive holds sidecar copies but no transcript copy is never pruned. Rare
  (it needs a transcript row deleted by hand, or a sidecar copied without
  its transcript), and it errs on the side of keeping.

### A2 `--agents` follow-up (from review)

- **`files --session <id> --agents` reads all of `session_files`.** The
  `--agents` fill sums every row per owner before the outer `session_id = ?`
  filter, and that filter is on a `COALESCE` column, so no index helps (the
  default looks the session up by primary key). About 100 ms on the live
  copy (Dec 2026); it grows with every session's file rows. A fix is a
  dedicated template filtering inside the derived table
  (`t.session_id = ? OR t.session_id LIKE ? || '/%'`), with a second
  parameter. The other fills aggregate tables their default queries already
  scan.

### Search counts some meta user entries as prompts (found in A3)

- **Status:** open, recorded by A3 (`openspec/changes/archive/2026-12-22-context-footprint/`, design D6) and not fixed
  there, because the fix changes search output.
- **Behavior:** `text.classify_user_entry` sorts a user entry by its text alone. A meta entry (`isMeta`)
  whose text looks like a real prompt is counted as one: messages from other sessions (`origin`, 364 in the
  Dec 2026 survey), hook feedback (`hookText` 57, `hookFeedback` 23, `hookKinds` 8) and skill bodies
  (`sourceToolUseID` 315, `invokedSkill` 35). Their text lands in the `user` role of `session_content`, so
  `sessions "<term>" --mine` can match words you never typed, and they count as user turns wherever
  `parsing.py` counts real prompts.
- **Where the footprint differs:** `footprint_shape` checks those fields first (DOMAIN.md, **Footprint
  piece**), so the two disagree on these entries.
- **Next step:** an OpenSpec change that applies the same field checks in `text.py` for every reader. It
  changes search results and counts, so it needs a `PARSER_VERSION` bump and before/after output in the
  change.

## After this phase

P0 is done, and so is the roadmap it unblocked: Phases 1–3 shipped as v1.0.0
(`.omc/plans/session-roadmap-p5-p6-finish.md`), and the 2026-12-18 spec-gap
triage shipped as PRs #4–#11. What's left:

- the items under **Open items to revisit** above;
- Phase 4 in `docs/2026-12-tool-comparison-and-phase-4-roadmap.md`: A0–A0d
  and A1 are done; A2–A8 are still proposed and awaiting approval per item.
