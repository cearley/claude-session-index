# Tool comparison and Phase 4 roadmap (December 2026)

Status: **proposed — awaiting the user's approval per item.** A0 approved 2026-12-18 and done (#16, #17).
A0b and A0c proposed 2026-12-18 and done (#19, #22). A0d approved 2026-12-18 (#24) and done (#25). A1 approved 2026-12-19 (#27) and done (#28).
A5 approved 2026-12-19 (#30) and done (#31), without the hook notice. A2 approved 2026-12-20 (#33) and done (#34). A3 approved 2026-12-21 (#36) and done (#37). A4 approved 2026-12-22 (#39) and done (#40).
Follows an earlier usage review and roadmap (Phases 1–3, F0–S4), which isn't published.
That roadmap's prerequisite is met: its open items (S3 docs pass, Final check) are done and
`feat/session-roadmap-dec2026` was merged and released as v1.0.0.

This document has four parts:

1. [Decision](#1-decision): keep building this repo, and why
2. [New use cases](#2-new-use-cases): what the user added on 2026-12-18
3. [Comparison summary](#3-comparison-summary): the alternatives reviewed, with traction evidence
4. [Phase 4 roadmap](#4-phase-4-roadmap): A0 (SQL out of Python modules), A0b (lint baseline, strict typing), A0c (typed records), A0d (typed CLI arguments and config), A1–A6, the companion browser (A7), and machine tagging (A8)

---

## 1. Decision

On 2026-12-18 the user compared this repo with eleven open-source alternatives against all of their
needs, weighted equally. **Decision: keep this repo as the engine.** Borrow specific ideas from
the active alternatives, and run `rpeck/claude-explorer` alongside it as an optional browser only
(see A7).

Reasons:

- Every tool in this space has the same maintenance cost: Claude Code's JSONL format changes without
  notice. Only this repo spends that cost on the user's own questions: billing time (UC3), audits
  and friction (UC4, N7–N9), the user's four `~/.claude*` homes, and the new setup post-mortems (§2).
- The most active alternatives are run by one person each, and none models ordered events,
  friction, or per-environment homes.
- Upstream `lee-fuhr/claude-session-index` has had no commits since 2026-02-02, so going back to
  upstream is not an option.

Revisit this decision if the maintenance budget (2–3 hours a month) is exceeded for two or more
months in a row, or if an actively maintained alternative gains ordered event logs and multiple
Claude homes.

## 2. New use cases

Added by the user on 2026-12-18. Every Phase 4 item maps to one of these or to UC1–UC5.

**UC6. Setup post-mortems.** Use indexed sessions to improve Claude Code plugins, hooks, skills
and mods.
- "Search across sessions for hooks that are behaving well or badly."
- After a multi-agent team coding session: "What was it about my setup that made this work so well?
  Which skills did it load, which MCP calls did it make, which guardrails did agents hit?"
- "Where was the friction? Were any tools or system prompts misleading or unnecessary?"
- "What noise filled up my context so fast?"

**UC7. Durable archive.** The index may act as the archive only if the raw JSONL is captured and
compressed. The user set `cleanupPeriodDays` to 9999 on about 2026-12-16; the live DB covers
2026-04-21 onward.

**UC8. Other coding agents.** Not used today, but wanted later (Codex first).

**UC5, expanded.** The tool should complement basic-memory, and may replace it for project status
and tasks. This needs design input from the user before it becomes an item (see §4, Open questions).

Constraints restated: local-first; Python/uv preferred (TypeScript/Node or Rust acceptable for
companions); 2–3 hours a month of maintenance; the main interface is the user asking Claude, inside
a Claude Code session, to search through the `session-index` skill.

## 3. Comparison summary

Traction checked through the GitHub API on 2026-12-18. "Last commit" means the default branch;
"90 d" counts from 2026-09-19. Anything with no default-branch commits in about three months is
disqualified, per the user's rule.

| Project | Language | Last commit | Commits 90 d | Releases 90 d | Contributors | Status |
|---|---|---|---|---|---|---|
| jhlee0409/claude-code-history-viewer ("Omnilogue") | TS (desktop) | 2026-12-15 | 100+ | 17 | 73 | Active; viewer, 30+ agents |
| rpeck/claude-explorer | Python/uv | 2026-12-17 | 100+ | 10 | 2 | Active; one main author |
| ticpu/claude-conversation-search-mcp | Rust | 2026-12-17 | 61 | 2 | 3 | Active; search + MCP only |
| kuroko1t/claude-vault | Rust | 2026-12-05 | 5 | 2 | 4 | Active; lossy archive (drops tool output and meta entries) |
| toabctl/aichronicles | Go | 2026-12-16 | 33 | 0 | 2 | Active, work in progress, no releases |
| FlorianBruniaux/ccboard | Rust | 2026-11-26 | 1 | 0 | 1 | Borderline; last release 2026-08-07 |
| lee-fuhr/claude-session-index (upstream) | Python | 2026-02-02 | 0 | 0 | 1 | Stale |
| FlorianBruniaux/cc-sessions | Python | 2026-09-01 | 0 | 0 | 1 | Stale |
| Stormix/transcripts-mcp | TS | 2026-09-06 | 0 | 0 | 1 | Stale |
| divmgl/clancey | TS | 2026-07-26 | 0 | 0 | 2 | Stale |
| kmizzi/claude-code-sessions | TS | 2026-06-26 | 0 | 0 | 1 | Stale |

"Chronicle" (mentioned on Reddit) could not be pinned to one repo; the closest match,
`chizhangucb/chronicle`, last released on 2026-09-13.

Ideas worth borrowing, by item:

| Idea | Source | Item |
|---|---|---|
| Archive on PreCompact + SessionEnd hooks; dedupe by message UUID | claude-vault | A1 |
| Parent/child subagent tree with per-agent tool, time and token totals | claude-explorer | A2 |
| Per-agent source adapters; list of agent history formats | claude-explorer, Omnilogue | A6 |
| Skill invocation counts from real `Skill` tool calls only, plus "retired" skills with no definition on disk | ccboard | A4 |

---

## 4. Phase 4 roadmap

### 4.0 Ground rules

All of the original roadmap's §4.0 ground rules still apply: verify the JSONL format against real
files from each environment before writing parser code; add anonymized fixtures under
`tests/fixtures/`; Conventional Commits; migrate the DB in place; back up the DB before a forced
re-index; run `verify-config-resolution` on any change to projects-dir resolution. In addition:

- **Push before starting.** Done: `main` is pushed (v1.0.0, then the 2026-12-18 spec-gap fixes,
  PRs #4–#13).
- **Stay zero-dependency** unless an item says otherwise. The package has no runtime dependencies
  today.
- **Refactor before you extend** (A0b). Every function over complexipy's threshold is recorded in
  `lint-baseline.json`, and the ratchet fails if its score rises. So the item that next changes such a
  function refactors it first, in its own `refactor:` commit with CLI output unchanged, and only then
  extends it. `docs/TECH-DEBT.md` names the item for each function. The same goes for the size rules
  (`too-many-*`, module line count): a module or function already over a limit isn't made bigger. The
  ratchet enforces this already, because size-rule messages carry the count.

### Items

**A0. Move SQL out of the Python modules (code health; do before A1–A4).** *Approved 2026-12-18. Done: #16, #17.*
Today about 100 `execute` calls carry SQL inline, in three kinds: the schema plus about 20
guarded `ALTER TABLE` migrations (`indexer.py`), fixed queries (mostly `indexer.py`), and
dynamic queries built with f-strings from optional filters and `--by` dimensions (`search.py`,
`analyzer.py`). A1–A4 add tables and queries, so settle the pattern first.

Decision (2026-12-18): a small in-repo loader, standard library only. Libraries considered:
- **aiosql**: active and dependency-free, but its query methods are created at runtime, so pyright
  can't see them without a typed wrapper. It also can't express the dynamic queries. Not adopted;
  the loader below borrows its `-- name:` file convention, so switching later stays cheap.
- **PugSQL** (needs SQLAlchemy 2; last release 2025-12), **PyPika** (SQL built in Python, weak
  FTS5 support; last release 2026-02), **MyBatis-style XML mappers** (untouched since 2019): rejected.

Work:
- **Schema and migrations.** Move the DDL to `session_index/sql/schema.sql`, and each migration to
  a numbered file (`sql/migrations/NNNN_<name>.sql`) tracked with `PRAGMA user_version`. Add a
  one-time bootstrap that reads an existing DB's columns, works out which migrations it already
  has, and sets `user_version`, so existing DBs upgrade in place (ground rule: never require
  deleting `sessions.db`).
- **Fixed queries.** Put them in `.sql` files with `-- name: <query_name>` headers (for example
  `sql/indexer.sql`, `sql/search.sql`). A loader of about 40 lines (`session_index/sql/__init__.py`,
  `importlib.resources`) exposes each file as a class with one annotated `str` attribute per query,
  checked at load time: a missing or extra name raises immediately. Call sites become
  `conn.execute(SQL.insert_event, params)`; `row_factory`, `executemany` and transactions are
  unchanged.
- **Dynamic queries.** Keep each base SELECT in a `.sql` file with named slots (`{where}`,
  `{group_by}`, `{order_by}`, `{col}`). Python fills slots only from whitelisted fragments
  (dimension name → fragment maps); values always stay `?` parameters. Move WHERE-building into
  one `Filters` helper shared by `find()`, `cost()`, `activity()`, `friction()` and the
  analytics queries, instead of each method building its own `conditions`/`params` lists.
- **Packaging.** Add `[tool.setuptools.package-data] session_index = ["sql/*.sql", "sql/migrations/*.sql"]`
  so `uv tool install` ships the files.
- **Tests.** One test loads every named query and runs `EXPLAIN` on it against a fresh schema
  (slots filled with each whitelisted fragment), catching SQL typos and missing columns. One test
  runs the bootstrap against a pre-A0 DB fixture and checks the resulting schema matches a fresh one.

Design decisions (2026-12-18, after the spec-gap fixes in PRs #4–#13):
- **Migrations can be `.sql` or Python steps.** One ordered list. Each step is either
  `sql/migrations/NNNN_<name>.sql` or a registered Python function, for data rewrites that need
  the filesystem or config. `user_version` advances only after a step commits, so a step that
  defers (for example, because another writer holds the lock past the busy timeout) runs again on
  the next connect. D2's short-id project migration (`_migrate_short_project_ids`, which today
  runs a "are short ids left?" check on every `connect()`) becomes a Python step, and its ad-hoc
  check goes away. `PARSER_VERSION` re-parses stay separate: they're about transcript parsing,
  not schema.
- **Variable-length lists use `json_each`.** Write `col IN (SELECT value FROM json_each(?))`
  with one JSON-array parameter, so the SQL text never changes and the `EXPLAIN` test covers it
  as written. This replaces `env_condition`'s generated `IN (?, ?, …)`. SQLite 3.49 (the
  current runtime) has JSON built in.
- **PRAGMAs: connection setup is exempt; schema checks move.** `journal_mode`, `synchronous` and
  `busy_timeout` stay in Python in one shared connect helper, and the acceptance rule exempts
  them. The `PRAGMA table_info` checks that guard `ALTER TABLE` move into the migration
  bootstrap, where `user_version` replaces them. This also removes `SessionSearch.connect()`'s
  `source_env` `ALTER TABLE`: read paths must not change the schema.
- **Fragments to whitelist** include the constants added since A0 was drafted: `LAST_ACTIVE`,
  `PROJECT_KEY`, `PROJECT_LABEL`, `PROJECT_JOIN` and `PROJECT_MATCH` (`search.py`). They all
  feed the shared `Filters` helper. `analyzer._analytics_filters` is already close to that
  helper's shape, so start from it.

Do it in steps, one commit each (Conventional Commits: `refactor:`): schema and migrations, then
fixed queries file by file, then dynamic queries with `Filters`. Existing CLI output must not change
(the characterization tests from Phase P0 cover this).

*Acceptance:* no `SELECT`/`INSERT`/`UPDATE`/`DELETE`/`CREATE`/`ALTER` literals remain in
`session_index/*.py` except slot fragments in the whitelist maps; `just lint` and the full test
suite pass; the live DB upgrades in place (after a backup) and `sqlite3 .schema` matches a fresh
install; `find()`'s complexipy score drops.

**A0b. Lint baseline, ratchet and strict typing checks (code health; do before A1).** *Approved 2026-12-18. Done: #19.*
`just lint` (and the local Stop-hook gate, which runs it) reports every finding in a touched file. Most of them
predate the change, so a new finding looks like an old one, and each change ends with a hand count against the
previous commit. A0 ran into this on every step. Current totals for `session_index/`: about 148 pyright
findings, about 70 ruff findings, and 10 functions over complexipy's threshold.

Work:
- **Ratchet.** A tracked baseline file (`lint-baseline.json`) holds every current finding, keyed without line
  numbers, so moving code doesn't count as new. `just lint` checks the whole package (about 4 s) and fails only
  on findings that aren't in the baseline. For complexipy, that means a function newly over the threshold, or an
  already-listed function whose score rose. `just lint --all` still prints everything, and
  `just lint-baseline` rewrites the file. A finding that gets fixed leaves the baseline the next time it is
  rewritten, so the baseline only shrinks.
- **Strict typing checks.** The goal is well-typed code whose types map naturally to Rust (a possible
  future port): structs, enums and serde. pyright moves from `standard` to `strict` (1,793 errors on
  `old-history`, not the 207 first estimated, mostly unknown types from untyped dicts and rows), and ruff adds
  `ANN` (68 missing annotations today)
  including `ANN401` (no explicit `Any`). Both go under the ratchet, so new code must be fully typed from
  the start. The mechanical part is fixed here: implicit-Optional defaults (`x: str = None` becomes
  `x: str | None = None`), and `self.conn` possibly being None (one "connected" accessor that raises a clear
  error when used before `connect()`). Behavior doesn't change, except for that error message on misuse.
- **Type conventions doc** (`docs/TYPES.md`). How a Python type maps to Rust, stdlib only (the
  zero-dependency rule stands):
  - `@dataclass(frozen=True, slots=True, kw_only=True)` maps to a `struct`; `Enum` maps to an `enum`
    (`class X(str, Enum)` while the floor is Python 3.10).
  - A union of dataclasses with a `Literal` tag field maps to an enum with data; `X | None` maps to
    `Option<X>`.
  - No `Any`, and no dicts with mixed value types in APIs.
  - Explicit `to_json`/`from_json` at the JSON boundary stand in for `serde`.

  Linters enforce "typed"; the doc covers "Rust-shaped", for review.
- **Ruff rule decisions.** Turn off `magic-value-comparison` (PLR2004): 14 findings, and most of its
  "magic values" are well-known (exchange counts, prefix lengths). Pass `usedforsecurity=False` to the md5
  file hash. Give the two bare `except: pass` blocks in `topic_capture.py` (a hook must never fail the
  user's turn) a narrow exception type, or a `noqa` with the reason. Leave the size rules (`too-many-*`)
  on, under the ratchet.
- **Complexity policy, no refactors here.** Ground rule: refactor a function over the threshold in the
  roadmap item that next changes it, before extending it. Record the mapping in `docs/TECH-DEBT.md`:
  `backfill_all`/`index_incremental` go first in A1 (the archive sweep runs on every index pass);
  `extract_exchanges`/`format_context`/`format_analytics` go with A1/A2 (the archive fallback reads) as the
  `analyzer.py` split TECH-DEBT.md already recommends; `scan_transcript` goes with A2; the rest are fixed
  whenever something touches them.

*Acceptance:* `just lint` passes on `main`; a test shows it fails on an injected new finding and passes on
a pre-existing one; pyright is strict and ruff selects `ANN`, both ratcheted; the implicit-Optional and
`self.conn` findings are gone; `docs/TYPES.md` exists; the full test suite passes and CLI output doesn't change;
TECH-DEBT.md has the per-function plan.

**A0c. Typed records (code health; do after A0b, before A1).** *Approved 2026-12-18 (#21). Done: #22; pyright strict findings 1,643 → 914 (target ≤ 1,150). OpenSpec change: `openspec/changes/archive/2026-12-18-typed-records/`.*
Most of the query API passes data around as dicts. About 40 functions return `dict` or `list[dict]`, mostly
`dict(sqlite3.Row)` from `search.py` and `analyzer.py`, and the CLI formats them by key. Under strict
checking every key read is an unknown type, and the shape maps to Rust as a `HashMap<String, Value>`, not a
struct.

Work:
- Each query gets a frozen dataclass row type, following `docs/TYPES.md`: sessions, activity buckets, cost
  and friction rows, analytics sections, audit and memory reports. A small typed mapping turns `sqlite3.Row`
  into it, with columns checked against the dataclass fields, so a renamed column fails a test.
- `--by` choices and other closed string sets become `Enum`s. Optional analytics keys (`estimated_cost` only
  with a price table) become explicit `X | None` fields, or a separate type.
- The CLI's table, CSV, Markdown and JSON output read the dataclasses. JSON goes through explicit `to_json`,
  so key names and order stay exactly as they are.
- `parsing.TranscriptFacts` and the indexer's upsert dict get the same treatment where they cross a module
  boundary. (Done for `TranscriptFacts`; the upsert dict stays inside the indexer and goes with `_parse_session`'s
  refactor, `docs/TECH-DEBT.md`.)

*Acceptance:* no public function in `search.py`/`analyzer.py` returns `dict`/`list[dict]`; the
characterization tests and an old-vs-new CLI comparison on a DB copy show byte-identical output; pyright strict
findings drop well below A0b's baseline (the ratchet records the new floor).

**A0d. Typed CLI arguments and config (code health; do after A0c, before A1).** *Approved 2026-12-18 (#24). Done: #25; pyright strict findings 914 → 639 (target ≤ 700). OpenSpec change: `openspec/changes/archive/2026-12-19-typed-boundaries/`.*
After A0c, a third of the remaining pyright strict findings sit at two input boundaries that no later item owns:
`cli.py`'s handlers read an untyped argparse namespace (267 findings), and `config.py` returns `config.json` as a
plain dict (42). A malformed config isn't handled either: a file holding `[]` crashes every command that reads a setting, and the
hook, and a wrongly typed value (`"clients": "Acme"`) goes through silently.

Work:
- Each subcommand gets a frozen record of its arguments. A handler maps argparse's namespace to it once, through a
  checked mapping, so an option and its field can't drift apart. The parser moves to its own module, so `cli.py`
  doesn't grow.
- `config.json`, the env vars and the defaults resolve once into a frozen `Config` record. The getters keep their
  signatures. An unreadable or non-object file reads as absent, and a wrongly typed value falls back to its
  default, each with one stderr line from `sessions` (the hook stays silent).
- A1 adds `archive_dir` and new flags on top of these types.

*Acceptance:* no handler or helper in `cli.py` reads the namespace except to map it; a test fails when a subcommand's options and its
record differ; the configuration spec's scenarios pass; CLI output is byte-identical for a valid config; pyright
strict findings fall, and the ratchet records the new floor.

**A1. Compressed raw archive (serves UC7).** *Approved 2026-12-19 (#27). Done: #28. OpenSpec change: `openspec/changes/archive/2026-12-19-compressed-raw-archive/`.*
*As built* (the design there supersedes the sketch below where they differ): copies go under
`<archive_dir>/<env>-<hash8>/<project-dir>/`, sidecar folders included (`memory/` isn't); gzip only (zstd needs
3.14); a grown transcript gets its new bytes appended as one more gzip member, not a full recompress; one
`archive_files` row per copied file (schema step 15); `sessions archive verify` also checks copies whose source is
gone, against a hash chain, and takes `--recompress` and `--repair`; pruning is opt-in (`archive_keep_days`). See
README § The raw archive and DOMAIN.md **Archived file**.
Keep a compressed, byte-exact copy of every session JSONL, so the index survives Claude Code's
cleanup and can always be re-parsed after a `PARSER_VERSION` bump.
- Location: `archive_dir` in config, default `~/.session-index/archive/<env>/<project-dir>/<session>.jsonl.gz`.
  Include subagent files (A2) in the same tree.
- Compression: stdlib `gzip` by default (zero-dependency; JSONL usually compresses 5–10×). Use
  `compression.zstd` when running on Python 3.14+ if it measurably helps. Record the codec in the
  file name.
- When to copy: in the SessionEnd and PreCompact hooks, **and** on every index pass, for any source
  file whose hash changed since its last archive copy. The index-pass sweep catches sessions the
  hooks missed, and resumed sessions that grew after their first copy.
- Reads: `analyzer.get_context()`, `sessions resume`, and the indexer fall back to the archive copy
  when the source file is gone. Never delete or change source files.
- New table or columns: archive path, archived hash, archived size, compressed size.
- CLI: `sessions archive status` (count, raw vs compressed size, sessions with no source file left)
  and `sessions archive verify` (decompress and compare hashes for sources still present).

*Acceptance:* after moving a fixture session's source JSONL out of the projects dir,
`sessions "<term>"`, `sessions context <id>` and `sessions resume` still work, and a forced re-index
rebuilds its rows from the archive. A resumed session's archive copy is replaced when its source
grows. `archive verify` reports zero mismatches on the live data.

*Follow-up (open, found 2026-12-22 by reading the code, not reproduced):* a trimmed transcript can overwrite its fuller
copy. With `CLAUDE_CODE_TRANSCRIPT_LOCAL_GC` set, Claude Code removes pre-compaction history from the file. The copy is
kept while the file is smaller, but once it grows past its old size, `archive._update` finds the tail changed and
`_full_copy` replaces the copy. Reproduce it in a test first, then keep the old copy. No environment here sets the
variable in its settings today.

*Follow-up (open, found 2026-12-22 by reading the code, not reproduced):* set-aside transcripts would be indexed as
separate sessions. Claude Code can keep a session's previous transcript as
`<session>.orphaned-<timestamp>-<suffix>.jsonl` beside the current one
(https://code.claude.com/docs/en/claude-directory). The index pass takes every `*.jsonl` in a project folder, so that
file would become a second session, count its work twice in the totals, and make `sessions index --session <prefix>`
ambiguous. Decide whether to skip these files or attach them to their session; the archive should keep them either way.
The other set-aside form, `<session>.jsonl.superseded-<timestamp>`, doesn't match `*.jsonl`, so it is neither indexed
nor archived. No environment here has an orphaned file today.

**A2. Subagent and agent-team transcripts (serves UC6; replaces N10, now approved).** *Approved 2026-12-20 (#33). Done: #34. Children are excluded from totals by default and added with `--agents`; their time is never counted. OpenSpec change: `openspec/changes/archive/2026-12-20-subagent-transcripts/`.*
- First verify, in each environment, where subagent transcripts live (expected
  `<project>/<session-id>/subagents/` and/or `agent-*.jsonl`) and where agent-team teammates'
  transcripts live. Record the shapes in DOMAIN.md before writing parser code.
- Index each subagent transcript as a child row: `parent_session_id`, `agent_id`, `subagent_type`,
  and the prompt it was given (truncated). Child rows get their own tools, skills, files, events,
  tokens and friction counts. Parent totals can include or exclude children with a flag.
- Search covers child transcripts; hits name the parent session and the agent.
- CLI: `sessions agents <session>` prints the tree (agent type, task, tool calls, active minutes,
  tokens, how it ended, or "completion not observed").
- Exclude child rows from UC3 time totals by default (their time overlaps the parent's).

*Acceptance:* for one real multi-agent session, `sessions agents <id>` lists every subagent with
plausible counts, and a term that appears only in a subagent transcript is found by search.

**A3. Context footprint (serves UC6: "what filled my context").** *Approved 2026-12-21 (#36). Done: #37. Built as two new tables (`session_turns`, `session_footprint`) rather than wider `session_events`, with the system prompt and tool definitions measured from the transcript's request shapes (Claude Code 2.1.322 on); `sessions footprint <id>` and `sessions footprint --by kind|tool|mcp|skill|reminder|hook|tool_def`. OpenSpec change: `openspec/changes/archive/2026-12-22-context-footprint/`.*
- Extend `session_events` (N7) so assistant turns carry usage (`input`, `cache_read`,
  `cache_creation`, `output`). Context size at a turn is `input + cache_read + cache_creation`.
- Give tool results, injected skill bodies, `<system-reminder>` blocks, hook outputs, MCP results
  and compaction summaries a `bytes` value. Measure these **before** F1's cleaning strips them from
  the search text. Estimate tokens with a fixed bytes-per-token ratio from config, and label it as
  an estimate.
- CLI: `sessions footprint <id>` shows context size over the session (turn number, size, biggest
  contributor since the last turn) and the top contributors by kind and name. `sessions footprint
  --by tool|skill|mcp|reminder [--days N]` ranks contributors across sessions.
- Don't name it `sessions context`; that command already exists.

*Acceptance:* on a fixture session with a known large tool result, that result is the top
contributor, and context size per turn matches the transcript's `usage` values.

**A4. Setup post-mortems (serves UC6).** *Approved 2026-12-22 (#39). Done: #40. Built as two new tables (`session_hooks`, `session_guardrails`) rather than a `hook` event for every run; only blocked and denied results change event kind (`hook_block`, `denied`), and friction counts don't change. OpenSpec change: `openspec/changes/setup-postmortems/`.*
- Verify first how hook activity appears in the JSONL: hook-added context, Stop-hook feedback,
  PreToolUse blocks, permission denials, and hook errors. Add the observed shapes to DOMAIN.md
  and to the event kinds (`hook`, `hook_block`, `denied`).
- `sessions postmortem <id>` (children included): skills loaded, in order; MCP calls by server;
  hooks fired and what they did; guardrail hits (blocks, denials, tool errors); friction counts;
  footprint highlights (A3); compactions.
- `sessions hooks [--name X] [--days N]`: per hook, how often it fired, blocked, errored, and how
  often a block was followed by a user correction or interrupt (a sign the hook misled the agent).
- `sessions skills --retired`: skills with history but no definition on disk (idea from ccboard).
- Skill: route UC6 questions to these commands, and have Claude compare a good session with a bad
  one by running `postmortem` on both.

*Acceptance:* for one real team session the user calls a success and one they call a failure,
`postmortem` output lets Claude answer the UC6 example questions with evidence the user agrees with.

**A5. Format-drift canary (protects the maintenance budget).** *Approved 2026-12-19 (#30). Done: #31, without the hook notice. OpenSpec change: `openspec/changes/archive/2026-12-20-format-drift-canary/`.*
- During parsing, record every entry `type`/`subtype`, content-block type, and top-level field
  seen, keyed by Claude Code version, in a small `format_observations` table.
- Keep a list of known values in the code. `sessions doctor format` lists values seen that aren't
  in it, with first-seen version, date, and a sample session ID. `--ack` marks them as reviewed.
- ~~The SessionEnd hook prints one line when new unacknowledged values appear. No other output.~~ Dropped:
  Claude Code shows no SessionEnd hook output (`systemMessage` is discarded, plain `terminalSequence` text is
  refused), checked live in the change's task 6.2. Run `sessions doctor format` after a Claude Code upgrade.

*Acceptance:* a fixture with an unknown entry type and an unknown field is reported by
`doctor format` (~~and the hook~~), and is no longer reported after `--ack`.

**A6. Source adapters for other agents (serves UC8; last priority).**
- Put the Claude Code parser behind an adapter interface (`discover()`, `parse()`, `watch_roots()`)
  building on `session_index/parsing.py`. Add a `source_agent` column (`claude-code` for all
  existing rows).
- First new adapter: Codex CLI (`CODEX_HOME`, default `~/.codex`). Use claude-explorer's and
  Omnilogue's Codex readers as format references; verify against real files.
- Only when the user starts using another agent.
- The Agent SDK's `SessionStore` was considered as the adapter interface (2026-12-22) and isn't one: it mirrors sessions
  run through the SDK to external storage, treats entries as opaque, has no parse step or file watching, and covers
  Claude sessions only. Borrow its `(project_key, session_id, subpath)` key, its split between listing sessions and
  loading entries, and the idea of one conformance test suite that every adapter must pass.
  See https://code.claude.com/docs/en/agent-sdk/session-storage.

*Acceptance:* existing tests pass unchanged after the refactor. With a Codex fixture, search and
`recent` return Codex sessions tagged `source_agent=codex`.

**A7. Companion browser: claude-explorer (decision record, no code here).**
Used only for reading transcripts in a web page. This repo stays the engine.
- It reads one Claude Code home (`CLAUDE_DIR`, default `~/.claude`). Run one instance per
  environment, each with its own data dir and port (see README or the setup note from 2026-12-18).
- Disabled on purpose: its MCP server (it would compete with the `session-index` skill), the
  claude.ai account fetch (not needed; stores a session cookie), and its archive copy (A1 is the
  archive; two copies waste disk).
- Drop it if it goes three months without commits, or if A2 and A3 make it unnecessary.

**A8. Machine tagging for sessions synced between computers (serves multi-machine use; do after A0d).** *Proposed
2026-12-19, not yet approved: the user syncs, or plans to sync, session folders between computers.* Rebuilds the
unmerged `multi-machine-indexing` branch (old-history, August 2026; its proposal, design and `machine-tagging` spec are
the starting point) on A0d's types rather than merging it. The branch predates A0–A0d: it conflicts with the
rewritten `config.py`, `cli.py` and `analyzer.py`, and adds its column with ad hoc `ALTER TABLE`s (one on
`search.py`'s read path) where main now migrates only through `schema.STEPS`.
- A synced peer folder is just another `projects_dirs` entry; the sync tool stays out of scope.
- `machine_names` (projects dir → label) and `machine_name` (this computer) become checked `Config` fields.
  `config.get_machine_name(dir)` resolves an explicit mapping first; a local default dir falls back to
  `machine_name`, then the short hostname (as the branch and its tests expect); an unmapped peer dir gets a label
  from its path (the folder above `projects`) and a warning, never the local name. The warning comes from
  `sessions` only; the hook stays silent, as in A0d.
- The `machine` column already exists (schema step 7, from F7), but every session gets this computer's full
  hostname, including synced-in ones, so no row is NULL and the branch's NULL-only backfill would relabel nothing.
  A8 resolves the name per projects dir and updates each dir's rows on every index pass, which also covers renames
  in `machine_names` and moves existing rows to the short form.
- `--machine` on `recent`, `find` and `analytics`: an exact name like `--env`, as a `Filters` condition and a field
  on their arg records, with `current` for this computer. A `machine:<name>` label goes next to `env:<name>` when
  results span more than one machine.
- The local `verify-config-resolution` script's scenarios 10–13 test this resolution; they become pytest tests
  beside `tests/test_config_resolution.py`, and the script drops them.

*Acceptance:* the branch spec's scenarios pass as pytest tests, with its backfill scenario rewritten for rows that
already hold a hostname; with a peer folder in `projects_dirs` and a `machine_names` entry, its sessions show and
filter by that machine, and local sessions by this one.

### Suggested order

1. ~~Finish Phases 1–3 (S3, Final check), merge, push.~~ Done (v1.0.0).
2. A0 (SQL out of Python), so A1–A4 write their SQL the new way from the start. Done.
2b. A0b (lint baseline, ratchet, strict typing checks), so A1 onward fails only on its own new findings.
2c. A0c (typed records), so A1–A4's new tables and queries return dataclasses from the start.
2d. A0d (typed CLI arguments and config), so A1's new flags and config key are typed from the start.
3. A1 (archive) → A5 (canary): protect the data and the maintenance budget first. Both done.
4. A2 (subagents) → A3 (footprint) → A4 (post-mortems). All done.
5. A6 when needed.
6. A8 (machine tagging) once a second computer's sessions are synced in; any time after A0d.

### Open questions for the user

- **UC5 / basic-memory:** should project status and tasks live in this index (derived from
  sessions) or stay in basic-memory with this tool supplying evidence? Decide before designing a
  `sessions status` command.
- ~~**A2 time accounting:** confirm that subagent time is excluded from UC3 timesheets.~~ Built that way (A2, #34):
  `activity` and `analytics` never count a subagent's time, since it overlaps its session's.
- ~~**A1 retention:** keep archive copies forever, or prune with a separate setting?~~ Answered 2026-12-19 and
  built that way: copies are kept forever by default; setting `archive_keep_days` (a whole number of 1 or more)
  opts in to pruning by age, and only sessions whose source is gone are pruned.
