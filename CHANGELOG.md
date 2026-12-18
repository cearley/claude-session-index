# Changelog

## [1.0.0](https://github.com/cearley/claude-session-index/compare/claude-session-index-v0.5.0...claude-session-index-v1.0.0) (2026-12-18)


### ⚠ BREAKING CHANGES

* point session-search/session-analyze at the unified sessions CLI

### Features

* add friction signals (N8) ([ae50397](https://github.com/cearley/claude-session-index/commit/ae50397f804be138d9e526619b6653325f072405))
* add memory-workflow overhead report (N9) ([54fb809](https://github.com/cearley/claude-session-index/commit/54fb80927ffcb2e07a52b60da0bd2f00a66e792c))
* add PostCompact handler storing the compaction summary (S4) ([aa9ad66](https://github.com/cearley/claude-session-index/commit/aa9ad66c59a2720d804d81003023752f81bd0bcf))
* add session_events and sessions audit first-tool (N7) ([9a40cc0](https://github.com/cearley/claude-session-index/commit/9a40cc01adbdd80fc8ba868e27afe39b4e6f713e))
* add session_events and sessions audit first-tool (N7) ([00ca610](https://github.com/cearley/claude-session-index/commit/00ca61092a58fa07ffa84fe42509a0ab9fba6c66))
* add sessions activity (active time by day/project) (N5) ([681faf1](https://github.com/cearley/claude-session-index/commit/681faf17d8b0650891bcba3f686b9aca5460a455))
* add sessions cost (N4) ([edc8f02](https://github.com/cearley/claude-session-index/commit/edc8f02cc7a13a736a39d71a8974b362a00482ae))
* add sessions resume, serving UC5 (N3) ([3d7acd7](https://github.com/cearley/claude-session-index/commit/3d7acd7aa5cf55c07aed13d95afd789523cc3158))
* break down analytics by env/model/skill/MCP server, add cost (S2) ([0ab6f82](https://github.com/cearley/claude-session-index/commit/0ab6f824296906a77c41621f426ced6b58d02381))
* break down analytics by env/model/skill/MCP server, add cost (S2) ([b5d54d3](https://github.com/cearley/claude-session-index/commit/b5d54d35d6997b2a25a358fc96832f092ffb0061))
* configure real clients, fall back to default_client (F7 wrap-up) ([8e3eea0](https://github.com/cearley/claude-session-index/commit/8e3eea0667a1f28cc7c7c83e64fd84127638f105))
* flag automated sessions, excluded by default (N6) ([e4770ea](https://github.com/cearley/claude-session-index/commit/e4770ea679ccbe77c39905be84c402e8ecde8f84))
* index Claude's replies and compaction summaries for search (N1) ([3c39fc8](https://github.com/cearley/claude-session-index/commit/3c39fc8965d1afd0ca7fb8091f33c5ba3f868d5c))
* **indexer:** add parser_version and a session_id collision warning (F0) ([73dadc4](https://github.com/cearley/claude-session-index/commit/73dadc416b8cf40f43b58132986e458904f858d5))
* **indexer:** compute active_minutes and active_days, not just wall-clock span (F4) ([01199ce](https://github.com/cearley/claude-session-index/commit/01199ce932c49c63da7de5817c6696e42ae70f04))
* model/exchange-count accuracy via session_models (F6) ([ac82345](https://github.com/cearley/claude-session-index/commit/ac82345fd95705265bbbd9d803c9a4e09a870e41))
* promote Project to a real entity, capture cwd/branch/version/entrypoint (F5) ([c99d955](https://github.com/cearley/claude-session-index/commit/c99d955ef54a69ee56ae501f27075c9077f554af))
* session-roadmap Phases 1–3 (F0–F8, N1–N9, S1–S4) ([cfa376d](https://github.com/cearley/claude-session-index/commit/cfa376d51c1b7e7cc7d694ab1ca2f719e0c2de2d))
* track Agent/Skill/slash-command use and detect real compaction (F2, F3) ([263fc03](https://github.com/cearley/claude-session-index/commit/263fc03416222bcb8a3b1276d033088683403f3b))
* track files touched per session (N2) ([dc5df61](https://github.com/cearley/claude-session-index/commit/dc5df617c6c8c0d520191c71db7b93e03c7d79c7))
* unify noise/text cleaning into session_index/text.py (F1) ([d89d19f](https://github.com/cearley/claude-session-index/commit/d89d19fdde7de3e76e2ddfabde01d9084df7ac66))
* write machine properly, auto-derive tags, drop direct-API synthesize (F7) ([d351cce](https://github.com/cearley/claude-session-index/commit/d351cce7c800eda03641cdbe9a9dd6b46726f0a9))


### Bug Fixes

* bound topic-capture state growth on SessionEnd (S4, partial) ([f7457c3](https://github.com/cearley/claude-session-index/commit/f7457c3748b4242652480eed7186ebdb85e5d054))
* bound topic-capture state growth on SessionEnd (S4, partial) ([58c4137](https://github.com/cearley/claude-session-index/commit/58c413735458557e19446ce4a532bea7df6a0be5))
* forward --project . to SessionSearch.activity() ([6ec7a02](https://github.com/cearley/claude-session-index/commit/6ec7a02c86085bfc2a43d2678cca5fba368f2206))
* narrow _parse_session's try to file I/O only (Step 2, Commit D) ([c4f5f7a](https://github.com/cearley/claude-session-index/commit/c4f5f7ada459b76812bd16053f36953cde0d9ac8))
* point LaunchAgent at the real uv-tool entrypoint (F8) ([2c4c764](https://github.com/cearley/claude-session-index/commit/2c4c7640e0b2a99c912ec6e6e559f9699efd2d23))


### Documentation

* add domain baseline and usage review/roadmap ([dc51e00](https://github.com/cearley/claude-session-index/commit/dc51e00269c1ffd9c86d498f865e5555bb520880))
* add tool comparison and Phase 4 roadmap ([7c92814](https://github.com/cearley/claude-session-index/commit/7c928144ac227b372d7fccea247d47447a74b79d))
* bring README/CLAUDE.md up to date with final schema and commands (S3) ([335643a](https://github.com/cearley/claude-session-index/commit/335643a499e80238d065fd75460413ec8ab6bc75))
* list Activity by day in invariant 3's snapshot-table enumeration ([acd715f](https://github.com/cearley/claude-session-index/commit/acd715f2c769dc33ffdaeaf0a75c977dbfec47d2))
* mark Phase 1 complete, record the live DB migration (F8 wrap-up) ([567c322](https://github.com/cearley/claude-session-index/commit/567c32274135621fb75fa8708eb20df56154a25b))
* record Phase 1-3 final check results (P6) ([596b32d](https://github.com/cearley/claude-session-index/commit/596b32d253e11756ed0f9fcc8d584e84c02abd63))
* record Step 1's cli.py complexity numbers in TECH-DEBT.md ([f913eab](https://github.com/cearley/claude-session-index/commit/f913eab930f58fb2cc6d9edcfd9b32d833814246))
* record Step 2's before/after complexity numbers in TECH-DEBT.md ([714354a](https://github.com/cearley/claude-session-index/commit/714354a75d3473cb923cee17ab34eea8c8cff796))
* record Step 3's results in TECH-DEBT.md, close out Phase P0 ([ee16d4c](https://github.com/cearley/claude-session-index/commit/ee16d4cf497c41678be894367f6c8b233871f6c6))
* route session-index skill to final command set (S1) ([b421f50](https://github.com/cearley/claude-session-index/commit/b421f50140f6bee29a7ef2f977d5d8b2d27d8f29))


### Code Refactoring

* point session-search/session-analyze at the unified sessions CLI ([356e3f2](https://github.com/cearley/claude-session-index/commit/356e3f2cd3e317c11219795de14194145534b3af))

## v0.5.0 — Multi-environment discovery, no configuration required

Multi-environment support used to require manually exporting `SESSION_INDEX_PROJECTS` in your shell profile. That's no longer necessary.

- **Automatic sibling-environment discovery** — with nothing configured, the tool now globs `~/.claude-*/projects` alongside the default `~/.claude/projects` and indexes them all. `SESSION_INDEX_PROJECTS`, `config.json`, and `CLAUDE_CONFIG_DIR` still work exactly as before and take precedence when set.
- **README clarifies why this fork exists** — front-and-center explanation of the multi-environment support this fork adds, why `pip install` won't work (upstream owns the PyPI package name), and credit for both authors.
- **Fixed version drift** — `pyproject.toml` had hardcoded `0.4.1` while `session_index.__init__.py` independently said `0.3.0`. `session_index.__version__` is now the single source of truth; `pyproject.toml` resolves it dynamically.

## v0.4.1 — Fix multi-env hook crash

- **Hotfix**: a multi-path `SESSION_INDEX_PROJECTS` (colon-separated) crashed all three hook handlers (`UserPromptSubmit`, `PreCompact`, `SessionEnd`) with `FileNotFoundError`. The singular `get_projects_dir()` accessor was treating the whole colon-joined string as one path; `find_session_file` and `get_project_names` now correctly iterate the plural `get_projects_dirs()`.

## v0.4.0 — Multi-Claude-environment support

Index sessions from multiple Claude home directories (e.g. personal, work, Bedrock) into one database, each tagged with the environment it came from.

- **`SESSION_INDEX_PROJECTS`** env var accepts colon-separated paths; **`projects_dirs`** list key in `config.json` (`projects_dir` still works for a single path)
- **`--projects-dir` flag is now repeatable** — `sessions --projects-dir /path/a --projects-dir /path/b`
- **`source_env` column** on the sessions table, migrating existing databases automatically
- **`--env <substring>`** filter on `recent`, `find`, and `analytics`; `--env current` resolves to `CLAUDE_CONFIG_DIR`
- **`env:<name>` label** shown in session results whenever multiple environments are present
- Skill and README updated with multi-environment usage guidance; install via `uv tool install` from this fork

## v0.3.1 — Stop titling everything "## Curation Data"

- **Smarter title auto-generation** — skips markdown headers, agent system prompts, and system caveats when picking a title from user messages. Tries up to 5 messages before giving up.
- Previously, 84+ sessions were titled "## Curation Data" and 20+ were titled "You are QA testing...". Now those get proper titles or null instead of garbage.

## v0.3.0 — Sessions have names now

The biggest annoyance is fixed: most sessions showed "(unnamed)" because only manually-titled sessions had display names. Now titles are auto-generated from compaction summaries or the first user message. Re-index with `sessions index --backfill` to see the difference.

- **Auto-generated session titles** — compaction summaries get parsed (including JSON blobs), and untitled sessions fall back to the first user message. No more walls of "(unnamed)".
- **`--days N` filter** — `sessions find --days 14` for arbitrary date ranges, not just `--week`
- **`--exclude-project` filter** — `sessions find --exclude-project "share memory"` to cut the noise
- **FTS5 crash fixes** — queries with periods (`CLAUDE.md`), hyphens (`session-index`), and reserved words (`index`) no longer crash. All search terms get quoted for safe literal matching.
- **CLI flag parsing fix** — `sessions "query" -n 5` now works correctly (the flag value was getting split from the flag)
- **`npx skills add` support** — skill moved to `skills/session-index/SKILL.md` to match the skills.sh registry convention. Install with `npx skills add lee-fuhr/claude-session-index`.
- **Conversational interface as primary UX** — README and skill rewritten to emphasize the natural language experience in Claude Code. The CLI is still there for power users.

## v0.2.0 — It looks good now

The output got a proper makeover. Conversations read like conversations. Analytics have visual hierarchy. And you don't have to set anything up anymore.

- **One command to rule them all** — `sessions` replaces the old `session-search` / `session-analyze` / `session-index` trio. Plain text defaults to search: `sessions "webhook debugging"` just works.
- Chat-like conversation display with 🧑/🤖 markers — you can actually tell who said what
- Box-drawing characters for session cards and exchange blocks
- Section headers with emoji in analytics (📊 📈 🔧 💬) for scannable output
- Cleaner search results with ◆ bullets and → resume commands
- Auto-indexing on first use — no more separate `--backfill` step, just run any command and it handles the rest
- Better stats display with visual structure instead of raw JSON
- The old commands still work if you prefer them

## v0.1.0 — Initial release

- Full-text search across all Claude Code sessions (SQLite + FTS5)
- Filter by client, project, tool, agent, tag, date
- Conversation context retrieval from session JSONL files
- Analytics: time per client, tool trends, session frequency, topic analysis
- Cross-session synthesis via Anthropic API (optional dependency)
- Live topic capture via Claude Code hooks (UserPromptSubmit, PreCompact, SessionEnd)
- Background indexing via macOS LaunchAgent
- Claude Code skill for natural language session queries
- Configurable paths via CLI flags, env vars, or config file
