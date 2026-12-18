## 1. Spec

- [x] 1.1 Write deltas; `openspec validate fix-reindex-metadata --strict`

## 2. Re-index refreshes every column

- [x] 2.1 Test: re-index after a `project_names` change updates `project_name`
- [x] 2.2 Test: re-index after the transcript's first entry changes updates `start_time`
- [x] 2.3 Test: a transcript moved to another project folder is re-parsed by `index` and its `file_path`/`project` updated
- [x] 2.4 Test: the same for `--backfill`
- [x] 2.5 Test: `index_incremental` re-parses a transcript that grew
- [x] 2.6 Implement (upsert columns; `_needs_reparse` path check)

## 3. First-run backfill honors projects directories

- [x] 3.1 Test: `ensure_indexed(db, projects_dirs=[...])` indexes those dirs; a non-empty DB is left alone
- [x] 3.2 Test: `sessions --projects-dir X recent` on an empty DB indexes X
- [x] 3.3 Implement

## 4. /tmp path check

- [x] 4.1 Test: `/tmp`, `/tmp/x`, `/private/tmp/x` automated; `/tmpfoo/x`, `/private/tmpfoo` not
- [x] 4.2 Implement

## 5. Last compaction summary

- [x] 5.1 Test: with two summaries from one parse, the later one in the transcript is shown
- [x] 5.2 Implement

## 6. Wrap-up

- [x] 6.1 `uv run pytest` green; `just lint` on touched files (no new findings)
