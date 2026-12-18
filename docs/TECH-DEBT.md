# Tech debt ledger

Durable record for Phase P0 (`.omc/plans/session-roadmap-p0-refactor.md`), the
refactor done before resuming the roadmap at Phase P1
(`.omc/plans/session-roadmap-remaining.md`). Created in Step 0 so it exists
from the start of P0, not as an afterthought (committed, unlike
`.omc/plans/`, so it survives across sessions/machines).

## Complexipy: before/after

Pinned `complexipy@9.0.0`, run as `uvx complexipy@9.0.0 session_index/`.
"Before" is the baseline captured at the start of P0 (2026-12-13, commit
`acd715f`). The two functions in **bold** are P0's actual targets — the ones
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
(20 at P0's baseline) to 1. Its WHERE-building moved into `search.Filters`
(chained, one whitelisted condition per call) and its SELECT into
`sql/search.sql`. On the same pass: `cost` 9 → 5, `activity` 8 → 1,
`friction` 4 → 1, `first_tool_audit` 5 → 1, `memory_report` 3 → 0, `search`
11 → 10. `analyzer.py::analytics` goes 8 → 9 because `_analytics_filters`
(5) is now inlined as one `Filters` chain.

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
| `analyzer.py::extract_exchanges` | 37 | A1/A2 | The archive fallback reads go through it. Split `analyzer.py` into its two responsibilities (see Deferred below). |
| `analyzer.py::format_analytics` | 37 | A1/A2 | Same `analyzer.py` split. |
| `indexer.py::SessionIndexer._parse_session` | 27 | whichever item next changes it | |
| `analyzer.py::format_context` | 25 | A1/A2 | Same `analyzer.py` split. |
| `indexer.py::SessionIndexer.backfill_all` | 24 | A1, first | The archive sweep runs on every index pass. |
| `indexer.py::SessionIndexer.index_incremental` | 24 | A1, first | Same as `backfill_all`. |
| `config.py::get_project_names` | 18 | whichever item next changes it | |
| `topic_capture.py::prune_stale` | 18 | whichever item next changes it | |
| `cli.py::format_result` | 16 | whichever item next changes it | |

## Key decisions from this phase

- Legacy standalone CLIs (`session-search`, `session-analyze`) collapse into
  `cli.main` rather than gaining a new `format.py` — `_env_label`,
  `_resume_command`, `format_result` move into `cli.py`, which already holds
  the rest of the output-formatting helpers (`_print_activity*`).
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
| `analyzer.py`: `format_analytics`, `extract_exchanges`, `format_context` | Out of scope per the plan's Step 3 notes — when tackled, split `analyzer.py` along its actual two responsibilities (reading transcripts for display vs. running SQL analytics + formatting them), not function-by-function by complexity score. |
| `config.py::get_project_names` | Not named in any P0 step. |
| `analyzer.extract_exchanges`/`last_messages` as a *third* raw-JSONL reader | DOMAIN.md invariant 4 currently names two parsing-boundary readers (`SessionIndexer._parse_session` / `parsing.scan_transcript` post-P0, and `topic_capture.py`'s tail-reader); these `analyzer.py` functions are a third, narrower one (read for display of an already-identified session, never to establish identity or index). DOMAIN.md invariant 4 should be updated to name all three. |
| `indexer.py::main()` (the `session-index` entry point) | Explicitly out of scope per the plan: not in complexipy's failure list, and serves direct indexer control (`--backfill`, `--incremental`, single-session re-index, `--stats`) that `sessions index` doesn't fully overlap with. |
| Complexipy threshold check in CI/lint-delta | Done locally in A0b: `just lint` ratchets complexipy scores against `lint-baseline.json`. CI doesn't run it yet. |
| `topic_capture.load_state` | A state file holding valid JSON that isn't an object (for example `[]`) comes back as-is, despite `-> dict`, and `STATE_FILE.exists()` sits outside the `try`. Found in A0b's review. Whichever item next changes `topic_capture.py` fixes it; an input for A0c's proposal. |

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

## After this phase

P0 is done, and so is the roadmap it unblocked: Phases 1–3 shipped as v1.0.0
(`.omc/plans/session-roadmap-p5-p6-finish.md`), and the 2026-12-18 spec-gap
triage shipped as PRs #4–#11. What's left:

- the items under **Open items to revisit** above;
- Phase 4 (A1–A7) in `docs/2026-12-tool-comparison-and-phase-4-roadmap.md`,
  still proposed and awaiting approval per item.
