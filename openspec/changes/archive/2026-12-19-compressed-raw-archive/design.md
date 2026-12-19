# Design

## Context

See proposal.md for the motivation. Current shapes:

- **Source files.**
  - A session is `<projects_dir>/<project-dir>/<session_id>.jsonl`, with an optional sidecar folder,
    `<project-dir>/<session_id>/`, holding `subagents/` (1,742 files, 409 MB here), `tool-results/` (268 files,
    20 MB) and the odd file such as `session-memory/summary.md`.
  - `<project-dir>/memory/` is per-project, not per-session.
  - On this machine, 535 transcripts are on disk (about 810 MB). 1,301 of the 1,836 indexed sessions have none.
- **Index passes.**
  - `backfill_all` and `index_incremental` (`indexer.py`, complexity 24 each) are two near-copies of one walk:
    projects dir → project folder → `*.jsonl`, then `_needs_reparse` → `_parse_session` → `_upsert_session`.
  - `_file_hash` is an MD5 of size and mtime, not of content.
  - Both passes visit only files on disk, so a row whose transcript is gone is never re-parsed (invariant 2).
  - `docs/TECH-DEBT.md` gives both functions to A1, to refactor first.
- **Readers of a transcript path.**
  - `_parse_session` (27) opens `session_path`.
  - `analyzer.extract_exchanges` (37) and `analyzer.last_messages` open `file_path` and return nothing when it's
    missing. `get_context` and the resume card (`cli._format_resume_messages`) pass them the `file_path` column.
  - The hooks find the live file themselves (`topic_capture.find_session_file`).
- **The live DB** is at `user_version` 0, and read paths never migrate. A read command can run before any writer
  has added a new table.
- **`sessions.session_id` is the primary key**, and `sessions.source_env` is the projects-dir path.
- **Hooks.**
  - SessionEnd: cleanup, a final topic, then `trigger_full_index`.
  - PreCompact: topic capture only.
- **Sizes.**
  - `indexer.py` (818 lines), `cli.py` (933), and `analyzer.py` (649) are over the 500-line limit, and roadmap §4.0 doesn't let them grow.
  - `topic_capture.py` is at 483.
- **Python.** The venv is 3.12, so `compression.zstd` (3.14) isn't available. gzip at level 6 measured 2.9× on the
  20 largest transcripts (193 MB → 67 MB in 4.1 s); they embed images.

## Goals / Non-Goals

**Goals:**
- Every file of every session on disk gets a byte-exact gzip copy, kept current by every index pass and by the
  hooks, without ever changing a source file.
- `context`, `resume` and a due re-parse work from the copy once the source is gone.
- `archive status` and `archive verify` make the archive's state checkable.
- Pruning is opt-in.
- Output is unchanged for every existing command, on migrated and unmigrated DBs; no function over a limit grows
  (§4.0).

**Non-Goals:**
- Sessions already deleted.
- Parsing subagent files (A2).
- zstd.
- A restore command.
- Cross-environment or cross-machine deduplication (A8).
- Archiving `memory/` folders.

## Decisions (for approval)

**D1. Layout: one gzip file per source file, mirroring the source tree.**
- A session's files go under `<archive_dir>/<env_name>-<hash8>/<project-dir>/`:
  - its transcript as `<session_id>.jsonl.gz`;
  - each sidecar file as `<session_id>/<relative path>.gz`.
- `<env_name>` is the name used for `env:` labels (`claude`, `bedrock`, …). `<hash8>` is the first 8 hex digits
  of the SHA-256 of the projects-dir path. So two projects dirs never share a folder, even when both are named
  `.claude/projects`, and the same session id in two environments gets two copies, as it does on disk.
- gzip level 6. The `.gz` suffix records the codec. A later codec adds a suffix, not a migration.
- Folders are created 0700 and files 0600: transcripts hold whatever was pasted into a session.
- **Alternatives.**
  - One tar.gz per session: replacing it means rewriting the whole bundle each time one subagent file changes, and
    a reader has to scan it.
  - A content-addressed store: deduplication isn't needed, and paths stop being browsable.
  - The bare env name: two `projects` dirs with the same parent name would overwrite each other.

**D2. One `archive_files` row per copied file (schema step 15).**
- **Columns:**
  - `source_path` (PK, the absolute source path, as stored in `sessions.file_path` for a transcript);
  - `session_id`;
  - `source_env`, the projects-dir path, identical to `sessions.source_env`;
  - `is_transcript`;
  - `archive_path` (UNIQUE), relative to `archive_dir`, and `archive_ino`, the copy's inode;
  - `source_size` (the bytes actually copied), `source_mtime_ns`;
  - `sha256`, the hash chain over the copy's gzip members (D3), as lowercase hex. For a one-member copy it is the
    plain SHA-256 of the copied bytes;
  - `members`, the number of gzip members in the copy;
  - `tail_offset` and `tail_sha256`: where the last 4 KB copied start (`max(0, source_size - 4096)`), and their
    SHA-256;
  - `compressed_size`, the copy's valid length in bytes, and `archived_at`.
- An index on `(source_env, session_id)`, and no foreign key: a hook can archive a session before its first index
  pass.
- A separate table keeps the `sessions` upsert untouched.
- SQL lives in `sql/archive.sql` (`ArchiveSQL`). Rows map to the frozen `ArchiveFile` record in
  `records/archive.py`, one field per column, checked by `tests/test_records.py`.
- `archive_path` is relative so that moving `archive_dir` doesn't strand every row (D3).

**D3. When and how a file is copied.**
- **Cost.** Spotting a change is two `stat`s per file, O(1): the source, and the copy's existence and inode.
  Updating a grown transcript is O(new bytes), which is the floor: each new byte has to be read and compressed
  once. A full copy, O(n), happens only for a first copy, a rewrite, a sidecar file or a recompression.
- **What is due.** Each file is compared with its row:
  - no row, the row's file missing under the current `archive_dir` (a moved or emptied archive), or a copy with
    another inode than `archive_ino` or shorter than `compressed_size` (a crash between a replace and its commit, or
    a row-less copier's replace): full copy, whether or not the source changed;
  - size and `st_mtime_ns` unchanged: nothing;
  - a `.jsonl` file that has grown and passes the tail check: append;
  - anything else (a rewrite, the same size with a new mtime, any changed non-`.jsonl` file): full copy, subject
    to the shrink rule.

  The append and shrink rules apply to every `.jsonl` file, `subagents/*.jsonl` included.
- **Tail check, O(1).** Read the source's bytes from `tail_offset` to the row's `source_size` (at most 4 KB) and
  hash them. If they equal `tail_sha256`, the file only grew. If not, it was rewritten, and gets a full copy.
- **Locks.** A per-file `fcntl.flock` on a `.lock` file beside the copy covers all file I/O on that copy.
  `BEGIN IMMEDIATE` covers only the row check and update, so the DB lock is never held during file I/O.
- **Every copier compares against the row it started from.** A full copy, an append and a recompression each
  remember the row's `source_size`, `source_mtime_ns` and `archive_ino` when they begin. If any differs at the
  check, the copier drops its work. There is no "larger wins" rule, so a sidecar file rewritten shorter updates
  normally.
- **Append.** Transcripts are append-only, and a gzip file may hold several members one after another, which
  `gzip.open` and `zcat` read as one stream when nothing trails the last member. So:
  1. `stat` the source first. Outside any lock, read from the row's `source_size` to the `stat` size only,
     compressing it into one new member in memory, hashing it and counting its bytes.
  2. Take the file lock. If the copy is longer than `compressed_size` (a failed earlier append), truncate it back.
     Append the member and `fsync`.
  3. In one `BEGIN IMMEDIATE`, check the row is the one the append started from. If so, update it (`source_size`,
     mtime, `members`, `sha256`, tail, `compressed_size`) and commit. If not, truncate the copy back to the length
     it had before step 2, then commit nothing. Release the lock.

  This is the true O(new bytes) path: nothing old is reread or rewritten. A crash after the `fsync` but before the
  commit leaves bytes past `compressed_size`, which the next append truncates and every reader ignores. The
  alternative, copying the old `.gz` plus the new member into a temp file and `os.replace`-ing it, needs no
  truncation but is O(n) in disk writes on every update, which is what this decision removes.
- **Bounded reads.** `archive_store.open_copy(row, archive_dir)` is the one reader. It opens the copy, checks the inode, and
  decompresses only its first `compressed_size` bytes. `transcripts.readable`, `verify` and recompression all use
  it, so trailing bytes from a failed append are never read.
- **Hash chain.** `hashlib` can't resume a SHA-256 from a stored digest, so a grown file's plain SHA-256 would
  need a full reread. Instead, with dₖ the decompressed bytes of member k and digests as raw 32 bytes:
  - H₁ = sha256(d₁), and Hₖ = sha256(Hₖ₋₁ ‖ sha256(dₖ));
  - `sha256` stores the last H as lowercase hex.

  An append extends it in O(new bytes). `verify` recomputes it member by member from the copy alone, so it still
  detects a corrupted copy whose source is gone, the case the archive exists for. Each member's gzip CRC catches
  damage inside a member; only the chain catches members that each pass their CRC but were dropped, duplicated or
  reordered. A one-member copy's chain is the plain SHA-256, comparable with `shasum`.
- **Full copy, in order:**
  1. `stat` the source (size, `mtime_ns`) before reading it.
  2. Outside any lock, stream it through gzip into a temp file named `.tmp-<random>` in the destination folder,
     hashing and counting bytes as it goes. `source_size` is the count, not the `stat` size. `fsync` the temp file.
  3. Take the file lock. In one `BEGIN IMMEDIATE`, check the row is the one the copy started from. If not, delete
     the temp file. If so, `os.replace` it over the old copy, `fsync` the folder, and upsert the row, with
     `members` = 1 and the new `archive_ino`. Release the lock.

  So a crash or a second writer leaves either the old copy or a complete new one, never a partial file. A crash
  after the replace but before the commit leaves a row whose `archive_ino` no longer matches the file, so the next
  change gets a full copy instead of an append onto the wrong file. A row without its file heals on the next pass,
  and a file without its row is overwritten by the next copy.
- **Recompression.** Many small members compress a little worse. When a copy has more than 64 members, the index
  pass or the background copier (D4) rewrites it as one member: it reads the copy through `open_copy`, recomputes
  the chain, and writes a full copy from the decompressed bytes (not the source, which may be gone), landing as a
  full copy does. If the recomputed chain doesn't match the row, it leaves the copy as it is and reports it.
  `sessions archive verify --recompress` does the same for every multi-member copy. Both are O(n), off any
  interactive path. The bytes don't change.
- **Stale and orphan files.** The sweep deletes `.tmp-` files older than an hour in the folders it visits (the
  session's project folder and its sidecar folders). In the session's sidecar folders it also deletes a copy that
  has neither a row nor a source, checked under its file lock. A copy without a row whose source exists is
  overwritten by its next copy instead, and one elsewhere whose source is gone is kept: it may be a hook's only
  copy, written on an unmigrated DB. `status` and `verify` ignore temp files, `.lock` files
  and the copy-errors log (D4).
- **Shrink rule.** If a `.jsonl` file is now smaller than its row's `source_size`, the copy is kept, and the file
  counts as shrunk in `status`. Transcripts are append-only, so a shorter one is damage or a rewrite, not progress.
  Other sidecar files (`.meta.json`, results) are small and rewritten in place, so they always get a full copy.
- **Sidecar walk.** `os.walk(followlinks=False)`, regular files only; symlinks and special files are skipped.
- **Duplicates are accepted.** A projects dir reached twice (a symlink, or listed twice in config) is archived
  once per path. `status` counts sessions archived more than once.

**D4. Who copies.**
- **Index passes.** `archive.sweep_session(conn, transcript, source_env, archive_dir)` runs once per transcript,
  inside the shared per-file step (D6), and covers its sidecar folder too. Each pass costs two `stat`s per file
  plus a copy only for files that changed. `SessionIndexer` takes an `archive_dir` parameter, defaulting to the
  config value, so tests pass a tmp one.
- **Hooks, off the critical path.** They guard against the pass not running before Claude Code's cleanup. Each
  starts the copy as a detached background process and returns without waiting, so starting it costs O(1)
  whatever the transcript's size. The copy shares no file with the hook's other work.
  - SessionEnd starts it right after cleanup, before the topic and the synchronous re-index.
  - PreCompact starts it whenever it finds the transcript, whether or not there's a topic, for the transcript only;
    the sidecar folder is left to the pass.
  - The spawn and the copier live in `archive_spawn.py`. The hooks call `archive_spawn.start_copy(transcript,
    transcript_only=…)`, imported inside the two handlers so UserPromptSubmit doesn't load it. It resolves the DB
    and archive dir from config, in the parent, and calls `archive_spawn.spawn_copy(...)`.
  - `spawn_copy` runs `subprocess.Popen([sys.executable, <path of archive_spawn.py>, "copy", "--db=…",
    "--archive-dir=…", "--source-env=…", ["--transcript-only"], "--", <transcript>])`, with
    `start_new_session=True`, stdin, stdout and stderr sent to `DEVNULL`, and no wait. It returns the `Popen`,
    so tests can wait on it. Options take the `=` form and `--` precedes the transcript, so no value is read as
    an option.
  - Running `archive_spawn.py` by path, with the script-mode import pattern, works both installed and in script
    mode, which `python -m` doesn't. It relies on its folder being on `sys.path`, so the child's environment has
    `PYTHONSAFEPATH` removed. `PYTHONWARNINGS` and `PYTHONDEVMODE` are removed too: they would turn script
    mode's relative-import `ImportWarning` into a failure, and the child has nowhere to print.
  - The hook drops the `Popen` while the copier runs. It ignores only the `subprocess … is still running`
    `ResourceWarning` that this raises at exit, so the hook prints nothing even under `PYTHONWARNINGS=error`.
  - The DB, archive dir and source env are passed explicitly, so the child never resolves config on its own.
  - The copier opens the DB with `mode=rw` through the package's `connect`, never creates it, doesn't migrate,
    and doesn't switch its journal mode: a DB with the table was made WAL by its pass, and one without it keeps
    its header unchanged. With no DB, or no `archive_files` table, it sweeps without a connection: the copy is
    still written and the row is skipped; the next pass adds it. A DB it can't read is logged, and the copy is
    still written without rows. A pass whose DB lacks the table (step 15 deferred on a lock) skips the sweep
    instead, since its next connect migrates.
  - If the child can't import the package, it appends one line to the copy-errors log with the standard
    library alone and exits.
  - `source_env` is `str(path.parent.parent)`, the same string the pass stores, so the copier's `source_path` and
    `source_env` equal the pass's for the same file.
  - A copier racing a pass or another copier is covered by the file lock and D3's started-from check.
  - The hook exits 0 whether or not the spawn succeeds; it prints one stderr line if it fails, nothing otherwise.
    A0d's rule stands: the hook prints nothing about config.
  - The copier writes nothing to stdout or stderr. It appends one line per failure to
    `<archive_dir>/.copy-errors.log`, keeping the last 200 lines, and the next pass retries the copy. The index
    pass logs its sweep's failures there too, through the same helper (`archive_store.log_problems`), and prints
    nothing about them. `archive status` shows the count and the latest line.
- **Config.**
  - `archive_dir: str`, default `~/.session-index/archive`, overridden by `SESSION_INDEX_ARCHIVE`;
  - `archive_keep_days: int | None`, default `None` (keep forever). Only an integer ≥ 1 is accepted. `0`, a
    negative number, a bool or any other type falls back to keep-forever with a problem line, as A0d's checked
    fields do.

  Both are checked `Config` fields (A0d), each with a getter. There's no off switch: UC7 makes the archive the
  point, and `archive_dir` can move it.

**D5. Reads go through one helper that gives a readable plain path.**
- `transcripts.readable(db_path, file_path)` is a context manager that yields a plain-file `Path`:
  - the source, if it exists;
  - otherwise, it looks up the transcript row in `archive_files` and decompresses the copy through
    `archive_store.open_copy` (D3, only its first `compressed_size` bytes) into a file in a `tempfile.mkdtemp()` folder, with its mtime set to the recorded `source_mtime_ns`. The folder is deleted on
    exit;
  - otherwise `None`. A DB without `archive_files` (unmigrated), or one that can't be read, means no copy. A copy
    that can't be read means `None` too; on the read paths (`context`, `resume`) it prints one stderr line,
    `sessions: archive copy unreadable: <archive_path> (<reason>)`, and the indexer's rebuild passes `quiet`.
- The lookup only happens when the source is missing, so a session on disk costs nothing extra.
- **No query changes.** `find_sessions` (`search.sql`, shared by `find`, `recent` and `resume`) and
  `context_session` stay as they are, and their records gain no fields. A join on `archive_files` would fail on an
  unmigrated DB, and read paths don't migrate.
- **Callers:** `get_context`, the resume card and the indexer's rebuild (D6). Each wraps its existing call.
  - So `extract_exchanges` (37), `last_messages` and `_parse_session` (27) don't change at all, and no function
    over the threshold is touched for the reads.
  - `docs/TECH-DEBT.md` moves `extract_exchanges`/`format_context` to A2.
- **Alternatives.**
  - Teach `extract_exchanges`/`_parse_session` to open gzip: that extends functions over the threshold, against
    §4.0.
  - Decompress in memory: `_parse_session` takes a path, and the temp file keeps its signature, stem and parent
    folder name.
  - Join `archive_files` into the read queries: breaks unmigrated DBs (above).

**D6. The index-pass refactor, then the rebuild.**
- **Refactor commit**, with CLI output unchanged:
  - `_session_files()` yields `(path, source_env)` for every transcript on disk;
  - `_index_file(path, source_env, force, existing)` does the `_needs_reparse` → parse → upsert step and returns
    its outcome;
  - `backfill_all` and `index_incremental` become loops over these, keeping their stats keys and messages.

  Both must end below the threshold (15).
- **Then the archive work.** The code lives in `archive.py` and `transcripts.py`; `indexer.py` gains only call
  sites.
  - the sweep (D4), called from `_index_file`;
  - after the walk, `archive.rebuild_candidates(conn, visited, force)` drives the rebuild from `sessions`:
    `sessions s JOIN archive_files a ON a.source_path = s.file_path AND a.is_transcript`, filtered in SQL to the
    rows due a re-parse (`WHERE (? OR COALESCE(s.parser_version, 0) < ?)`, with `force` and `PARSER_VERSION`), so a
    pass with nothing due gets no rows. It then keeps those whose `s.file_path` doesn't exist, skipping session
    ids the walk already visited. So a session that moved keeps its new
    `file_path` and content under `--force`, and the copy used is the one for the row's own path, not another
    environment's.
  - For each candidate (due only by `force` or by `parser_version`: its hash can't change, and it hasn't moved):
    - the rebuild parses the temp copy from D5, laid out as `<tmp>/<project-dir>/<session_id>.jsonl`, so the stem,
      folder name, size and mtime-based hash match the source's;
    - `file_path` and `source_env` are then set from the sessions row before the upsert; a row whose
      `source_env` is NULL (older than the column) takes the copy's.

  The rebuilt rows then equal the original parse, except `indexed_at` and `last_modified`.
- **`sessions index --session <id|prefix>`.** When no source file matches, `index_session` resolves the id through
  `sessions`, then through `archive_files` (a transcript a hook archived but no pass indexed), and rebuilds from
  that copy (`transcripts.archived_session`).
  - An indexed session is rebuilt only from the copy of its own recorded path. When the one indexed match has
    none, it's not found: it is never rebuilt from another environment's copy. Only with no indexed match (or
    several, none with a copy) does the lookup go on to the copies of sessions no pass indexed.
  - A prefix raises the `Ambiguous session ID` error only when it matches more than one session that has a copy,
    so indexed rows sharing a prefix with neither a source nor a copy still report `Session file not found`, as
    today.
  - Several environments holding a copy of the same unindexed id: the first in the configured projects dirs'
    order wins, else the first by `source_path`.
- **Rows with neither a source nor a copy** stay frozen, as today.
- **Pass totals.** A rebuild counts as indexed, and one whose copy can't be read as an error, with nothing
  printed. A skipped archive-only row isn't counted, so today's totals don't
  change when nothing is archived.

**D7. `archive status` and `archive verify`.**
- **Placement.**
  - New subparser `archive` with `status` and `verify`, in `cli_args.py`.
  - Records `ArchiveStatusArgs` and `ArchiveVerifyArgs` (with `recompress: bool` and `repair: bool`, from
    `--recompress` and `--repair`).
  - Handlers `_cmd_archive_status` and `_cmd_archive_verify` in `cli.py` (D2 of A0d: map first, read only the
    record). Their work and printing are in `archive_admin.py`, which reads copies through `archive_store.py`.
- **`status`** prints session and file counts, raw and compressed size with the ratio, archived sessions with no
  source left (counted with D6's join), shrunk transcripts, sessions archived more than once (D3), and indexed
  sessions with neither a source nor a copy, and the number of lines in `.copy-errors.log` with the latest (D4).
  One SQL query plus a `stat` per transcript.
- **`verify`**:
  - reads each copy through `open_copy`, member by member, recomputes the hash chain (D3) and compares it with
    the row's `sha256`, and checks the member count. Bytes past `compressed_size` (an unfinished append) are
    ignored here and truncated by the next append. If the copy's inode changed while it was read (a copier
    replaced it), it re-reads the row and the copy once;
  - also compares it with the source, when that exists with the row's size and mtime. A source that changed since
    is "pending", not a mismatch;
  - prints each problem (mismatch, unreadable, missing copy) and a summary, and exits 1 if there is any;
  - is read-only on the archive. With `--recompress`, it then rewrites each multi-member copy that passed as one
    member (D3), and reports how many. With `--repair`, it makes a full copy of each flagged file whose source
    exists and is unchanged since its row, and reports how many; the others stay flagged.
- On a DB without `archive_files`, both report an empty archive (status counts every indexed session as having no
  copy) and exit 0. Neither migrates. `status` and a plain `verify` open the DB `mode=ro`; with `--recompress` or
  `--repair`, `verify` opens it `mode=rw` (never creating it) and, finding no table, has nothing to act on, so it
  reports the empty archive the same way. The next index pass migrates and fills the archive.
- "No source left" counts only indexed sessions (D6's join). A session moved within its environment has two
  transcript copies, the old path's and the new one's, so it counts toward "archived more than once".
- `verify` compares only the first `source_size` bytes of an unchanged source, and stats it again after the read: a
  source that moved meanwhile (a live session) is pending, not a mismatch. A source that exists but can't be read is
  reported as such, under its copy's path.
- The status and verify tests, and the pruning tests, are in `tests/test_archive_admin.py`.
- **Keeping `cli.py` and `analyzer.py` from growing.** A refactor commit first moves the resume-card helpers
  (`_resume_command`, `_format_resume_*`, about 70 lines) from `cli.py`, and `last_messages` (used only by the
  card, about 36 lines) from `analyzer.py`, into `session_index/resume.py`, with bodies unchanged.
  - `_format_resume_meta` uses `cli._env_label`, so `_env_label` moves into `resume.py` too.
  - The moved helpers get public names (`env_label`, `resume_command`, `format_resume_entry`,
    `format_resume_meta`, `format_resume_messages`), so pyright's `reportPrivateUsage` has nothing new to flag.
  - `cli.py` imports them from `resume.py`, which it already imports, so there's no cycle.
  - `analyzer.py`'s lazy import and `tests/test_session_accounting.py` switch to `resume.env_label`, and no
    `cli._env_label` alias is kept. That removes their existing private-usage findings rather than adding any;
    `just lint-baseline` drops them without `--allow-growth`.
  - `search.py` doesn't change.

  D5 changes the card anyway, and the move pays for the new handlers and `get_context`'s wrap.

**D8. Pruning.**
- With `archive_keep_days` set, each index pass, after the walk, deletes the copies and rows of every archived
  session whose source transcript is gone and whose last activity is older than the cutoff. Pruning is opt-in, so
  every doubtful case keeps the copies.
  - Sessions are keyed by `(source_env, session_id)`, so pruning one environment's copy never touches another's.
  - Last activity, per transcript copy, is the later of `sessions.end_time` and the row's `source_mtime_ns`, with
    `sessions` joined on `file_path = source_path` (D6's join), so one environment's end time never prunes
    another's copy and a stale end time never hides recent writes. A session with several transcript copies (one
    moved within its environment) takes the latest, so it is due only when all of them are.
  - A session is pruned only when every one of its transcripts' sources is gone, and so is the transcript its
    `sessions` row records inside the same environment (a move no pass has copied yet): `os.stat` raising `ENOENT`
    or `ENOTDIR`. Any other error (a `PermissionError`) skips that session with a problem line.
  - A projects dir that can't be reached (renamed, unmounted, a sync gap), or that holds no `*/*.jsonl` at all
    (present but empty, such as a mount point without its volume), would make all its sessions look gone, so it is
    skipped whole with a problem line.
  - A session whose project folder is gone is skipped with a problem line. So deleting a whole project folder means
    its copies are never pruned. This is deliberate: it looks the same as a folder that is missing by accident, and
    pruning only ever follows Claude Code's own cleanup, which deletes transcripts and leaves the folder.
  - A missing `archive_dir` (an unmounted volume) skips the prune with one problem line that isn't logged, since
    logging would recreate the folder.
  - Sidecar copies are pruned with their session, even when a sidecar source still exists: the session is judged
    by its transcripts.
  - Each copy is unlinked under its file lock, and only if its row, read again under the lock, is still the one the
    prune read (D3's key). Each row delete is conditional on that key too, so a copy a copier lands meanwhile stays.
  - Each `archive_path` is resolved and checked to be inside `archive_dir` before it is deleted; one that isn't is
    skipped, its row kept, with a problem line.
  - Problem lines are logged only when the log doesn't already hold them, so the same skip doesn't fill its 200
    lines. Each session is pruned in its own try, so one failure doesn't stop the rest.
  - The files are unlinked first, and the row deletes committed after. A crash in between leaves rows whose copies
    are gone, which the next prune retries (and which no reader trusts, since `open_copy` fails on a missing copy).
  - Folders left empty are removed, inside `archive_dir` only. Lock files are never deleted (that is never safe
    against a copier holding one), so a folder that still holds lock files stays.
- A session with a source is never pruned, because its copy would come straight back.
- The index row stays and becomes frozen again.

**D9. Complexity and size rules.**
- **Functions that must not change:** `extract_exchanges`, `format_context`, `format_analytics`,
  `_parse_session`, `scan_transcript`, `prune_stale`, `format_result`, `get_project_names`, `last_messages` (moved
  unchanged).
- **Line budgets**, each against its count before group 0:
  - `indexer.py` (818): the refactor shrinks it, and the archive work adds only call sites; it ends at or below
    818.
  - `cli.py` (933): loses the resume helpers and `_env_label` (about 85 lines), gains the two handlers; ends below
    933.
  - `analyzer.py` (649): loses `last_messages` (about 36 lines), gains `get_context`'s wrap and an import; ends
    at or below 649.
  - `topic_capture.py` (483): the two hook calls and a lazy import add a few lines, with the spawn itself in
    `archive_spawn.py`; it stays under 500.
  - New modules stay under 500: `archive_store.py` (the on-disk format, the reader, the file lock and the
    copy-errors log), `archive.py` (the copy engine: sweep, full copy, append, recompress; and `rebuild_candidates`),
    `archive_spawn.py` (the hooks' `start_copy` and `spawn_copy`, and the copier's `copy` entry), `archive_admin.py` (status, verify and prune),
    `transcripts.py` and `resume.py`. `archive_store.py` imports none of the others, and only `archive_spawn.py` imports `archive.py`'s
    engine for the copier, so there's no cycle.
- **New code:** every new function is under the threshold and fully typed.
- Any other function over the threshold that turns out to need changes stops the work, and the question goes back
  to the user.

## Risks / Trade-offs

- **[Disk use]** About 420 MB to start here, and it grows. → `archive status` shows it, `archive_keep_days` caps
  it, and `archive_dir` can move it.
- **[First pass is slow]** The first pass after upgrading compresses everything on disk: about 1.2 GB, about half
  a minute at the measured speed (gzip level 6).
  - It runs inside the normal pass (LaunchAgent or `sessions index`), and later passes only stat.
  - The hooks only ever copy their own session, in the background.
- **[Recompressing a growing session]** Avoided: a grown transcript gets one appended member, O(new bytes), not a
  full recompress (D3). Detection stays two `stat`s per file.
- **[The pass doesn't run before Claude Code's cleanup]** This is why the hooks copy at all. SessionEnd starts the
  copy before its topic and re-index, and PreCompact as soon as it finds the transcript. Neither waits, so starting
  it costs O(1) and never delays the hook's other work or Claude Code. A session whose hooks didn't run, and that no pass reached, is lost as today.
- **[The background copy dies or is killed]** A full copy leaves the old copy (temp file and replace), and the
  stale temp file is removed later; an append leaves bytes past `compressed_size`, which readers ignore and the
  next append truncates (D3). A crash after a replace but before its commit leaves a row whose `archive_ino`
  doesn't match, so the next change is a full copy. The next pass finishes the job. Failures go to
  `.copy-errors.log`, which `status` reports.
- **[The copier runs on an unmigrated DB]** The copy is written without a row; the next pass migrates and adds it
  (D3's "file without its row").
- **[Many members compress worse]** A long session can collect many small members. → Recompressed past 64
  members, or by `verify --recompress` (D3).
- **[Tests write to the real archive]** The copier is a separate process, so a patched config wouldn't reach it.
  → `SessionIndexer` takes `archive_dir`, `archive_spawn.spawn_copy` passes the DB, archive dir and source env explicitly, an
  autouse fixture points the env vars at tmp paths, and a guard test checks the real archive is untouched.
- **[A rewrite that keeps the last 4 KB]** The tail check would take it for an append. Transcripts aren't
  rewritten in practice, and `verify` still compares the whole copy with an unchanged source, so such a copy shows
  as a mismatch.
- **[A shrunk transcript hides a real rewrite]** The newer, shorter version isn't archived. → `status` counts it,
  and the rule can be revisited if real rewrites turn up (A5's canary would see format changes).
- **[Temp files for reads]** `context` and `resume` on an archive-only session decompress to a `mkdtemp` folder,
  about 0.1 s for 25 MB. It's deleted on exit, and a crash leaves it in the OS temp dir.
- **[A rebuild rolls a row back]** A rebuild parses the copy, so when the copy lagged the source (the source grew
  after its last copy, then went away before the next pass or hook copied it), the row goes back to the copy's
  older state. → Accepted: the copy is all that is left, and every pass and the hooks keep it close.
- **[The rebuild drifts from a source parse]** → The forced re-index test compares every table's rows, except
  `indexed_at` and `last_modified`, against a parse of the original transcript.
- **[Duplicate copies]** A symlinked or doubly-configured projects dir is archived twice (D3). → Accepted, and
  `status` counts it.

## Migration Plan

- Schema step 15 adds `archive_files`, and `schema.sql` gains it for new DBs. Only writers migrate.
- Read commands, `archive status` and `archive verify` work on a DB without the table (D5, D7).
- No existing data changes.
- The first index pass fills the archive.
- Reverting the code leaves an unused table and folder, both safe to delete.
