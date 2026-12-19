# Proposal

## Why

The index is a projection of Claude Code's session files, and Claude Code deletes those files. Of the 1,836
sessions in the live index (April to December 2026), 1,301 have no source file left: they were cleaned up before
`cleanupPeriodDays` was raised on about 2026-12-16. Their rows are frozen. A `PARSER_VERSION` bump can't reach them,
`sessions context` and `sessions resume` can't read them, and their subagent transcripts, which A2 will parse, are
gone for good.

UC7 asks the index to act as the archive, and it can only do that if it keeps the raw files itself. The 535
sessions still on disk (about 1.2 GB with their sidecar folders) are the ones still worth saving, so A1 goes first
in Phase 4 (roadmap item A1, `docs/2026-12-tool-comparison-and-phase-4-roadmap.md` §4).

## What Changes

1. **A compressed, byte-exact archive of every session.** It holds each `<session>.jsonl` plus every file in its
   `<session>/` sidecar folder (`subagents/`, `tool-results/` and whatever Claude Code adds later). Each file is
   gzipped separately under `archive_dir`, default `~/.session-index/archive/<env>-<hash>/<project-dir>/`, where
   `<hash>` comes from the projects-dir path so two environments never share a folder. Per-project `memory/`
   folders aren't session data and stay out. Source files are never changed or deleted.
2. **When copies are made.**
   - **Every index pass** (`sessions index`, `--backfill`, the first-run backfill, the LaunchAgent) copies any
     source file that is new, or whose size or modified time changed since its last copy. Spotting a change is
     two `stat`s per file. A transcript that has shrunk keeps its old copy instead.
   - **A grown transcript gets only its new bytes copied** (any `.jsonl`, subagent transcripts included),
     appended to its copy as one more gzip member. The archive's own reader stops at the copy's recorded length,
     so the members decompress as one stream. That costs O(new bytes), not a recompress of the whole file. A check of the
     last 4 KB copied confirms it really was an append; a rewritten file gets a full copy. A copy that collects
     more than 64 members is recompressed as one.
   - **The SessionEnd and PreCompact hooks** start a copy of their own session in the background and return at
     once, in case no pass runs before Claude Code's cleanup. SessionEnd starts it before its topic and re-index.
     PreCompact copies only the transcript. The copier logs failures to `<archive_dir>/.copy-errors.log`, which
     `status` reports.
3. **Reads fall back to the archive.** When a session's source file is gone:
   - `sessions context` and `sessions resume` read the archive copy;
   - a re-parse (a `PARSER_VERSION` bump, or `sessions index --force`) rebuilds the row from it.

   Rows with neither a source nor a copy stay frozen, as today. No read query changes, so read commands keep
   working on a DB that hasn't been migrated yet.
4. **`sessions archive status` and `sessions archive verify`.**
   - `status` shows file and session counts, raw and compressed size, sessions kept only in the archive, and
     transcripts that shrank.
   - `verify` decompresses each copy, checks it against its recorded hash, and compares it with its source where
     that is still there unchanged. It exits 1 on any mismatch. `--recompress` also rewrites multi-member copies
     as one member,
     and `--repair` makes a fresh copy of each flagged file whose source is still there unchanged.
5. **Optional pruning.** `archive_keep_days` (default: keep forever) deletes the copies of a session whose source is
   gone and whose last activity is older than that many days. It accepts only whole numbers of 1 or more. Its
   index row stays. `archive_dir` and
   `SESSION_INDEX_ARCHIVE` choose the location.
6. **Refactors first.**
   - `backfill_all` and `index_incremental` (complexity 24 each) share one walk and one per-file step, so the
     archive copy plugs into one place.
   - `cli.py`'s resume-card helpers and `analyzer.last_messages` move into their own module, which the archive
     fallback changes, so the new `archive` handlers fit without `cli.py` or `analyzer.py` growing. `_env_label`
     moves with them, and `cli.py` imports it from there.

No change to search output, or to any existing option or config key. One schema step adds a table.

## Capabilities

### New Capabilities
- `session-archive`: keeping a byte-exact compressed copy of each session's files. Covers when copies are made and
  replaced, what reads fall back to them, the `archive status`/`verify` commands, and pruning.

### Modified Capabilities
- `session-indexing`: "Rows whose transcript is gone stay frozen" now applies only to rows with no archive copy. A
  row whose transcript is gone but archived is re-parsed from the copy when a re-parse is due, by `--force` too,
  and `sessions index --session` falls back to the copy.
- `session-resume`: the card reads the archive copy when the transcript is gone, and shows no prompts only when
  there is no copy either.

## Impact

- **Code:**
  - four new archive modules: `session_index/archive_store.py` (the on-disk format, the one reader, the file lock
    and the copy-errors log), `session_index/archive.py` (the copy engine), `session_index/archive_spawn.py` (the
    hooks' background copier) and `session_index/archive_admin.py` (status, verify, pruning and the rebuild
    candidates);
  - `session_index/transcripts.py`, which opens a transcript from its source or its archive copy;
  - `session_index/resume.py`, the resume card moved out of `cli.py` and `analyzer.py`;
  - `indexer.py`: the pass refactor, then call sites for the sweep and the rebuild;
  - the hooks in `topic_capture.py`;
  - `analyzer.get_context` and the resume card;
  - the `archive` subcommands in `cli_args.py` and `cli.py`;
  - config keys in `records/settings.py`;
  - records and SQL (`sql/archive.sql`, schema step 15).

  `indexer.py`, `cli.py` and `analyzer.py` are already over 500 lines, and none of them grows.
- **Disk:** about 420 MB to start on this machine (gzip level 6 measured 2.9× on the 20 largest transcripts,
  193 MB → 67 MB in 4.1 s; they embed images), growing with use. The first index pass after upgrading copies
  everything on disk, about 1.2 GB, which takes about half a minute.
- **Not in scope:**
  - recovering the 1,301 sessions already deleted;
  - parsing subagent files (A2);
  - zstd, which needs Python 3.14 and nothing has shown a need for;
  - a restore command;
  - sharing one copy across environments or machines (A8).
