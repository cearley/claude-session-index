## Why

Group B of the v1.0.0 spec gaps (`openspec/changes/archive/2026-12-18-baseline-v1-specs/proposal.md`, "Gaps noted while writing"):

- ✔ Re-index never updates `file_path`, `project`, `project_name` or `start_time` (`indexer.py` `_upsert_session`). So a `project_names` change never reaches existing rows. A moved transcript keeps pointing at its old path, which breaks `context` and `resume`. The collision warning's "the newer file will overwrite the older row" is only partly true.
- A moved transcript keeps its size and modification time, so its hash is unchanged and incremental indexing never re-parses it. That's true even once the upsert is fixed.
- ✔ The first-run auto-backfill ignores `--projects-dir` (`config.ensure_indexed` builds its own indexer with the default directories).
- The `/tmp` automated-session check is a plain string prefix, so `/tmpfoo` also matches.
- The resume card's "last compaction summary" is arbitrary when a session has several, because summaries from one parse share a capture time.

## What Changes

- Every re-parse writes all session columns, including `project`, `project_name`, `file_path` and `start_time`.
- Incremental indexing and backfill also re-parse a moved transcript: one whose stored `file_path` no longer exists and which now sits at a different path. A stored path that still exists means the same file reached through another directory, or a same-ID duplicate, so it doesn't trigger a re-parse on every pass.
- The first-run auto-backfill scans the same projects directories as the command that triggered it, so `--projects-dir` and `SESSION_INDEX_PROJECTS` apply to it.
- A working directory counts as scratch only when it is `/tmp` or `/private/tmp`, or a path under one of them.
- The resume card shows the compaction summary that came last in the transcript.

None of this is breaking. A row whose transcript moved, or whose `project_names` mapping changed, gets corrected on its next re-parse. Users of a fresh install who pass `--projects-dir` on their first command now get those directories indexed rather than the defaults.

## Capabilities

### Modified Capabilities

- `session-indexing`:
  - ADDED: A re-parse rewrites every session column.
  - ADDED: First run indexes the resolved projects directories. It replaces the REMOVED "First run indexes automatically".
  - MODIFIED: Incremental indexing and Backfill indexing (moved transcripts), and Session id collision warning (the overwrite is now complete).
- `automated-sessions`: the `/tmp` check is a path check, not a string prefix.
- `session-resume`: "Resume card shows the last compaction summary" is now deterministic.

## Out of scope

- Re-parsing automatically when the `project_names` config changes. It still needs `sessions index --backfill --force` or a transcript change. That's stated in the spec.
- Rewriting the `captured_at` of compaction-summary topics already stored. Rows from one parse keep their shared time, and transcript order breaks the tie.
- Compaction-summary topics are deduplicated on their first 120 characters. A later summary that repeats an earlier one's opening is therefore never stored, and the card shows the last *distinct* summary.

## Impact

- Code: `session_index/indexer.py`, `config.py`, `cli.py`, `search.py`.
- Tests: new `tests/test_reindex_metadata.py`. It also covers the gaps "`index_incremental` re-parse on file change" and "`ensure_indexed`" from the untested list.
