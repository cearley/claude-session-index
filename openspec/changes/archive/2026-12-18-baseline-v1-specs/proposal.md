## Why

The Dec 2026 roadmap (`docs/2026-12-usage-review-and-roadmap.md`, Phases 1–3) shipped as v1.0.0 without going through OpenSpec. `openspec/specs/` describes only `multi-projects-dir`, so most of what v1.0.0 does has no spec. Upcoming work, Phase 4 (A1–A7 in `docs/2026-12-tool-comparison-and-phase-4-roadmap.md`) and the junk-title cleanup task, will change that behavior. Without a baseline, those changes have nothing to write deltas against.

This change records v1.0.0's current behavior as specs. It describes; it doesn't change anything.

## What Changes

- Adds 11 capability specs covering behavior that already ships in v1.0.0.
- Updates `multi-projects-dir` only where it no longer matches `cli.py`.
- No code, test, CLI or schema changes.

Rules the specs follow:
- **Behavior only.** Tables, columns and invariants stay in `docs/DOMAIN.md`; specs link to it and don't copy it.
- **Every scenario is sourced.** Each one cites the test (`tests/test_*.py`) or `session_index/cli.py` code it came from. A behavior with no test is marked *(untested)*, not left out.
- **Today's behavior, not wishes.** Known gaps are listed under Out of scope, not written as requirements.

## Capabilities

### New Capabilities

- `session-indexing`: incremental, backfill, `--force` and `--session` indexing; re-parse driven by `PARSER_VERSION`; frozen rows; hook topics kept through re-index; the session_id collision warning.
- `transcript-text-cleaning`: classifying user entries, stripping harness noise, title selection, real-turn (exchange) counting.
- `session-metadata`: agent, skill and slash-command tracking; compaction detection; model usage; project identity (cwd, branch, version); machine, tags and client.
- `session-search`: full-text search over prompts and Claude's replies (`--mine`/`--claude`), safe query escaping, `--context`, and the `context` command.
- `files-touched`: `sessions files`, `files --session`, `find --file`.
- `activity-reporting`: active time with an idle-gap cutoff, the per-local-day split, `sessions activity` (ranges, grouping, formats), and `analytics` breakdowns.
- `session-resume`: `sessions resume` with `--project`/`--branch`, and the resume command line it prints.
- `event-log-audit`: the ordered event log and `sessions audit first-tool` (`--match`, `--within`, `--before-edit`).
- `usage-signals`: `sessions cost` (tokens, cache-hit rate, `price_table`), `sessions friction`, `sessions report memory`.
- `automated-sessions`: rules for flagging automated sessions, excluding them by default, and `--include-automated`.
- `topic-capture`: the four hook events (UserPromptSubmit, PreCompact, PostCompact, SessionEnd), capture cadence, the PostCompact summary, and state cleanup.

### Modified Capabilities

- `multi-projects-dir`: only if it's found to have drifted from `cli.py` (e.g. which commands take `--env`). Otherwise no delta.

## Out of scope

- Any code or test changes. Gaps found while writing are listed below rather than fixed.
- New junk-title patterns (`<hc …>`, `<pasted_content …>`, "This session is being continued…"). They're tracked as a separate task, and the title spec describes current behavior.
- Indexing subagent transcripts (G8 / roadmap N10, deferred to Phase 4 A2).
- Filling in `openspec/config.yaml` `context:`.

## Gaps noted while writing

Found while writing and reviewing these specs. **Not fixed here**: each is a candidate for its own change. ✔ = confirmed by the independent review with file:line evidence.

**Bugs and wrong-looking behavior**
- ✔ `sessions search ""` (or blank) crashes with an uncaught FTS5 syntax error (`search.py:27-28`, `:141-143`).
- ✔ The first-run auto-backfill ignores `--projects-dir` (`cli.py:1019`, `config.py:273`).
- ✔ Re-index never updates `file_path`, `project`, `project_name` or `start_time` (`indexer.py:577-596`). So the collision warning's "newer file will overwrite" is only partly true, and a `project_names` change never reaches existing rows.
- ✔ `files --session` needs the full ID, but the usage example in `cli.py:27` passes a prefix. `index --session` also needs the full ID (`indexer.py:509`), but CLAUDE.md says "by ID prefix".
- `sessions files` with no arguments lists every file, under the header `matches for 'None'` (`search.py:422`, `cli.py:661`).
- Search terms must all appear in one role's text. A term in the prompts plus a term in a reply doesn't match (`indexer.py:717-727`).
- An ambiguous ID prefix silently picks an arbitrary match (`analyzer.py:264-268`, `search.py:305`).
- `_`/`%` act as SQL wildcards, and matching ignores case, in `files`, `audit --match` and `report memory` (`search.py:422`, `:678`, `:721-722`).
- The resume card's "last compaction summary" is arbitrary when there are several, because they share one capture time (`indexer.py:422`).
- The resume command line doesn't shell-quote `cwd`, and prints `cd ?` when it's missing (`cli.py:177`, `:186`).
- Topic-capture state and topic files are only cleaned up at SessionEnd, so crashed sessions leak them. SessionEnd with no transcript also skips the state cleanup (`topic_capture.py:369-388`).
- The `/tmp` automated check is a plain prefix, so it also matches `/tmpfoo` (`indexer.py:317-319`).

**Inconsistencies between commands**
- ✔ Automated filtering is uneven. `search` and `files` include automated sessions. `resume` always excludes them and has no `--include-automated`.
- ✔ `analytics` reports wall-clock hours, while `activity` reports active time (`analyzer.py:435`, `:459-460`, `:523`, `:558`).
- `analytics`'s daily trend and tool trends ignore every filter (`analyzer.py:445-452`, `:485-502`).
- ✔ `analytics --week/--month` and `find --week/--days` compare naive local time against UTC timestamps, while `cost`/`friction` use UTC (`analyzer.py:391`, `search.py:248`).
- ✔ `--days 0` means all time on `cost`, `friction`, `report memory` and `find` (`cli.py:326`, `search.py:252`).
- ✔ `cost`, `friction`, `activity` and `analytics` group by the legacy `project_name`, not `project_id` (`search.py:65`, `:74`, `:453`).
- `cost`/`friction` filter on start time, but `report memory` filters on last activity (`search.py:518`, `:602` vs `:705`).
- `analytics --week --month` is accepted and `--week` silently wins. `activity --by` accepts any value and falls back to `day`.
- `topic_capture.py` doesn't use `text.classify_user_entry`, and its "every 10 exchanges" counts raw user lines.

**Doc drift**
- DOMAIN.md:113 says `compaction_summary` topics come only from `type:"summary"` entries. They also come from `isCompactSummary` entries.
- DOMAIN.md:389-390 (Tag) says nothing populates it, which has been stale since F7.
- DOMAIN.md:235 names `SessionIndexer._split_gap_across_days`, but it's now `parsing._split_gap_across_days`.
- CLAUDE.md says SessionEnd runs "an incremental index pass", but it re-indexes only that session.

**Tests**
- ✔ `tests/test_hook_topics_survive_reindex.py:97` asserts something always true (`len(rows) == len({ids})`).
- Untested areas worth covering first:
  - `_escape_fts_query` edge cases, and the empty query
  - `--env` on any command, and `_env_label`
  - the UserPromptSubmit periodic capture
  - `index_incremental` re-parse on file change
  - `activity --from/--to/--last-week`
  - `resume --project .`/`--branch` from the CLI
  - `ensure_indexed`

## Impact

- New files under `openspec/specs/` after archive. Nothing else changes.
