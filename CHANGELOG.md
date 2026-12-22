# Changelog

## [1.1.0](https://github.com/cearley/claude-session-index/compare/v1.0.0...v1.1.0) (2026-12-22)


### Features

* A1, a compressed raw archive of every session ([037690b](https://github.com/cearley/claude-session-index/commit/037690bd3ee57b1f6e32130bcf0cc3cdec4c05f4))
* add --agents to count subagent activity in usage totals (A2 group 5) ([a6abe20](https://github.com/cearley/claude-session-index/commit/a6abe20f584827b493516bf4d8221f81a32f3644))
* add `sessions agents`, a session's subagents as a tree (A2 group 3) ([0d12678](https://github.com/cearley/claude-session-index/commit/0d126789b71343e4d441ea51f689ecff11b6bbe7))
* add `sessions doctor format` to list and acknowledge format drift ([1c630c5](https://github.com/cearley/claude-session-index/commit/1c630c5b096e7896db84221ee7a7c50e6a67cbe9))
* add sessions archive status and verify, and opt-in pruning ([9088812](https://github.com/cearley/claude-session-index/commit/90888120a5890df4414db4aa36cd694a0029766b))
* add sessions footprint --by (A3 group 6) ([38db5d5](https://github.com/cearley/claude-session-index/commit/38db5d57bb2a0d1d11375e07672c2c3d8702caca))
* add sessions footprint &lt;session&gt; (A3 group 5) ([ddd79ad](https://github.com/cearley/claude-session-index/commit/ddd79adf9bd47e491b1cb7c2d4197054bd0bb613))
* add the context footprint, sessions footprint (A3) ([756d036](https://github.com/cearley/claude-session-index/commit/756d036c13a9af776cef3d159cbafcab2b22aba7))
* add the context-footprint pure pass (A3 group 2) ([415189c](https://github.com/cearley/claude-session-index/commit/415189c343c7f0956ae84788d0e2138e16449c8c))
* add the footprint_bytes_per_token config key (A3 group 4) ([4957da0](https://github.com/cearley/claude-session-index/commit/4957da0dcb1122c9c61b3433aee1dbea562418f5))
* archive every session's files as byte-exact gzip copies ([8bf4f9a](https://github.com/cearley/claude-session-index/commit/8bf4f9afd10bfcc4ea75b8449a3c34c61a64acfe))
* format-drift canary (A5): record transcript-format values and add sessions doctor format ([320d69e](https://github.com/cearley/claude-session-index/commit/320d69e9d3fbc5ffeba7406241002494dc632ed0))
* index subagent and agent-team transcripts (A2) ([5920229](https://github.com/cearley/claude-session-index/commit/59202298eee8751b306a616e494c9349a70f5b01))
* index subagent transcripts as children of their session (A2 group 2) ([3583d6e](https://github.com/cearley/claude-session-index/commit/3583d6e0b89b9dfa2efb5fe8f2c830d26e10cefc))
* observe transcript-format values, with a shipped known-value list ([383df6b](https://github.com/cearley/claude-session-index/commit/383df6be8f179bb20295c8c7ca9640e9914f07ef))
* read and rebuild sessions from the archive ([bd8a641](https://github.com/cearley/claude-session-index/commit/bd8a641e3f71d97eec37c3f598d0a070ec71fcfa))
* record subagent transcript shapes and add the pure link pass (A2 group 1) ([91ed6b2](https://github.com/cearley/claude-session-index/commit/91ed6b294ed66be651e3ca347c8fb9f6b9197505))
* record transcript-format observations during every parse ([0f68219](https://github.com/cearley/claude-session-index/commit/0f6821976af6fbc877e8d46ed4b1902d6e7cf664))
* search subagent transcripts and show which agent matched (A2 group 4) ([1a23c23](https://github.com/cearley/claude-session-index/commit/1a23c23dca62de13852352a6ff0ed3115f66260a))
* store context footprints, parser version 18 (A3 group 3) ([1b7e7f6](https://github.com/cearley/claude-session-index/commit/1b7e7f67d581a5302484023df28d9ada88f4cae7))


### Bug Fixes

* check config.json into a typed Config instead of crashing on bad input ([aac830f](https://github.com/cearley/claude-session-index/commit/aac830fa752f2b0605af6410d1aef3c6a6ecfbfe))
* consistent session accounting and full-path project identity ([fda7e28](https://github.com/cearley/claude-session-index/commit/fda7e2858bf1fbfedc96028637049eb56e7ec5ad))
* consistent session accounting and full-path project identity ([2d87d21](https://github.com/cearley/claude-session-index/commit/2d87d21ce07fb330e1bd047ef919e9aea7f9f43d))
* fit the footprint label columns to their longest name (A3 group 8) ([0bd6b56](https://github.com/cearley/claude-session-index/commit/0bd6b56916cbeaa53f444548935a8644410c4b65))
* harden search queries and session-ID prefix lookup ([74ba434](https://github.com/cearley/claude-session-index/commit/74ba434b6b331f7bb74157026d83990f221e519a))
* harden search queries and session-ID prefix lookup ([bcbe706](https://github.com/cearley/claude-session-index/commit/bcbe70695e49c088abca55c1fac71ed3b27420be))
* match --env environments exactly instead of by substring ([6e43443](https://github.com/cearley/claude-session-index/commit/6e4344311e21f5c536b15107e2726f7c8cc00732))
* match --env environments exactly instead of by substring ([53fd9dc](https://github.com/cearley/claude-session-index/commit/53fd9dc700dd937bdb965ec587d5e88efb1c31a7))
* read a non-object or uncheckable hook state file as empty ([5122436](https://github.com/cearley/claude-session-index/commit/5122436d3a12dd6006567db9d47e89e440b23174))
* refresh all session columns on re-index and honor --projects-dir on first run ([2c51a20](https://github.com/cearley/claude-session-index/commit/2c51a20b3319d708ff0d3a70701dc001e9019a6f))
* refresh all session columns on re-index and honor --projects-dir on first run ([69a7228](https://github.com/cearley/claude-session-index/commit/69a7228be0bef4fce6e7588b14fe0e1bba3ea9d1))
* shell-quote resume commands and stop topic-capture leaks and miscounts ([ea71233](https://github.com/cearley/claude-session-index/commit/ea71233ef362e594949171e0f78763d33532490a))
* shell-quote resume commands and stop topic-capture leaks and miscounts ([a03bd65](https://github.com/cearley/claude-session-index/commit/a03bd65c67751f37cb296739bcb0cb6ebb678cfe))
* unify period-flag windows on last activity with UTC cutoffs ([d5fa382](https://github.com/cearley/claude-session-index/commit/d5fa382df8e68694575586a4eec3d91c74b41391))
* unify period-flag windows on last activity with UTC cutoffs ([42a69d6](https://github.com/cearley/claude-session-index/commit/42a69d63cf6a1e464bc390692312483a80d8232e))


### Documentation

* add A0 (move SQL out of the Python modules) to the Phase 4 roadmap ([b5d01d8](https://github.com/cearley/claude-session-index/commit/b5d01d8ed76ded27fff4ef4b3ca0b8e9c96e65b8))
* add A0 to the Phase 4 roadmap and mark its prerequisites done ([0f87dbe](https://github.com/cearley/claude-session-index/commit/0f87dbee41992e38cd005772ddfd07b2f7ffb8ce))
* add OpenSpec baseline specs for v1.0.0 ([eb550c4](https://github.com/cearley/claude-session-index/commit/eb550c4d248e526666917e8222aa8bd496b04beb))
* archive OpenSpec change fix-doc-drift-and-test-hygiene ([b1f2c0e](https://github.com/cearley/claude-session-index/commit/b1f2c0e75467a39be67ec558b6ecd5ecbd573d3d))
* archive OpenSpec change fix-env-exact-match ([caf7880](https://github.com/cearley/claude-session-index/commit/caf788064174a242bc4cec086de162ffbee4b3fc))
* archive OpenSpec change fix-env-exact-match ([042b037](https://github.com/cearley/claude-session-index/commit/042b037740a3731d1096d49be387b29e20661877))
* archive OpenSpec change fix-resume-and-topic-capture ([9e79262](https://github.com/cearley/claude-session-index/commit/9e7926296290667a5a1c435febe6e7054ccbdb97))
* archive OpenSpec change fix-session-accounting ([81a6413](https://github.com/cearley/claude-session-index/commit/81a641370b7cbc1025a0c0361acfc9f58c757f5d))
* archive OpenSpec change unify-time-windows ([83c62fa](https://github.com/cearley/claude-session-index/commit/83c62fa861421c9f0df421725f8853b2500ddf51))
* archive OpenSpec changes fix-search-and-id-lookup and fix-reindex-metadata ([05a0510](https://github.com/cearley/claude-session-index/commit/05a0510eda4064c2567a5da3ed16a8296c964492))
* correct the A4 proposal after comparing with Claude Code's docs ([3917a26](https://github.com/cearley/claude-session-index/commit/3917a26c810c2b576bc031d6c9f8ed2783665573))
* describe A0d's typed CLI arguments and checked config ([ca33218](https://github.com/cearley/claude-session-index/commit/ca332186ba758f849b1ca83007ebabcdf8b31a27))
* document subagent indexing, `sessions agents` and --agents (A2 group 6) ([1528e93](https://github.com/cearley/claude-session-index/commit/1528e93b670c142a39743a640dad833d2dc82777))
* document the context footprint (A3 group 7) ([a581ec5](https://github.com/cearley/claude-session-index/commit/a581ec5725296634bba3e93db0eac2ce43b9ad1f))
* document the raw archive, and record A1's live check ([13ac501](https://github.com/cearley/claude-session-index/commit/13ac5010488cdaffa0083adac7686d2a3f7246d8))
* fix DOMAIN.md drift and tighten the compaction-topic test ([49ecc7e](https://github.com/cearley/claude-session-index/commit/49ecc7e143df0e7266a702fcededc6f146b3cea8))
* fix DOMAIN.md drift and tighten the compaction-topic test ([e37848a](https://github.com/cearley/claude-session-index/commit/e37848a3fc052012449a89c9e32673178e37314b))
* mark A0c done and describe the records package ([1d6d038](https://github.com/cearley/claude-session-index/commit/1d6d0388ebd4add4b9b3b0ab8b7634ec920460c1))
* mark the Phase 4 roadmap's prerequisites as done ([17f1671](https://github.com/cearley/claude-session-index/commit/17f16710c5101baa184856465486c2f5c22aab3d))
* note set-aside transcripts as an open A1 follow-up ([00dafaf](https://github.com/cearley/claude-session-index/commit/00dafafcdfc9c73cc1097a77f8a37375ba4831cb))
* propose A0b (lint ratchet, strict typing) and A0c (typed records) ([2406f3e](https://github.com/cearley/claude-session-index/commit/2406f3ed3b8f7a089a8f56436c3c0b0ef6e0fd15))
* propose A0b, a lint baseline and ratchet before A1 ([03f2507](https://github.com/cearley/claude-session-index/commit/03f25078989427dc9bbe0d33647088a3cbf6ff3f))
* propose A0c, typed records for the query API ([eb079ad](https://github.com/cearley/claude-session-index/commit/eb079ad1a724833fb28b8c842b30ef093eecb7e6))
* propose A0c, typed records for the query API ([e4691ee](https://github.com/cearley/claude-session-index/commit/e4691ee26eaa5a14f1d07a016457227f5cc2635b))
* propose A0d, typed CLI arguments and config ([37c45bb](https://github.com/cearley/claude-session-index/commit/37c45bb19206c371a6be82baa73b117c7ea10c88))
* propose A0d, typed CLI arguments and config ([6123eaf](https://github.com/cearley/claude-session-index/commit/6123eaf73395cc60d0ba37a5b2a5eaed281c2df6))
* propose A1, a compressed raw archive of every session ([ba8732a](https://github.com/cearley/claude-session-index/commit/ba8732a2dc33672299a343fdf76ecb8cb98c95bd))
* propose A1, a compressed raw archive of every session ([59af4e9](https://github.com/cearley/claude-session-index/commit/59af4e9df85a3e07631aa2544068ed38c14c44f4))
* propose A2, indexing subagent transcripts (OpenSpec) ([a0ae3d2](https://github.com/cearley/claude-session-index/commit/a0ae3d2766e99aacf5d75d7aad57577077e30e35))
* propose A2, indexing subagent transcripts, as an OpenSpec change ([9e1b366](https://github.com/cearley/claude-session-index/commit/9e1b366ef51f2211dc0fcb5608f728a9751e5f0f))
* propose A3, the context footprint, as an OpenSpec change ([a7f3084](https://github.com/cearley/claude-session-index/commit/a7f308400d59f1cd138ab7a6ed976e63ad5207b0))
* propose A3, the context footprint, as an OpenSpec change ([23c4323](https://github.com/cearley/claude-session-index/commit/23c432331af7eeab09e8e9fb54ddfe8ae663d5aa))
* propose A4, setup post-mortems, as an OpenSpec change ([6c6ecab](https://github.com/cearley/claude-session-index/commit/6c6ecab906aca420d0dd309e891179da1965cf88))
* propose A4, setup post-mortems, as an OpenSpec change ([fbd3a28](https://github.com/cearley/claude-session-index/commit/fbd3a288297d084cb4544700e8040aa936d25154))
* propose A5, the format-drift canary (OpenSpec) ([74f8597](https://github.com/cearley/claude-session-index/commit/74f8597b260b086232289d0ef01564636a97caa4))
* propose A5, the format-drift canary, as an OpenSpec change ([af6d11c](https://github.com/cearley/claude-session-index/commit/af6d11cbf7c449f73610352c6d90628477fbe118))
* propose roadmap item A8, machine tagging for synced sessions ([983856e](https://github.com/cearley/claude-session-index/commit/983856e8cd28f47a1c27de8c39f52076f5aea7c7))
* record A0 design decisions and approve A0 ([aa85dbe](https://github.com/cearley/claude-session-index/commit/aa85dbee88a60a1d49da40dfe51e4edb4bccc3c6))
* record A0 design decisions and approve A0 ([475ac0b](https://github.com/cearley/claude-session-index/commit/475ac0b9ac455eff92890aaeaf0e376349fd9f4b))
* record the A5 live check and drop the SessionEnd notice from the change ([af62b67](https://github.com/cearley/claude-session-index/commit/af62b67b534e6af817e98637d00f4b5fdcffd008))
* record what transcripts hold of each API request (A3 group 1) ([f3922a1](https://github.com/cearley/claude-session-index/commit/f3922a1b7fd3914cbfc89e864a7e2a7b32377e86))
* refactor-before-extend rule, complexity plan, type conventions (A0b step 4) ([fd19361](https://github.com/cearley/claude-session-index/commit/fd1936137d96b1e99e3b7370af36cf32a4aa31bc))
* track split-role search as an open item in TECH-DEBT.md ([d3d5d86](https://github.com/cearley/claude-session-index/commit/d3d5d86280083d2c3e80fadf2c53d7d1a91a4e41))
* track split-role search as an open item in TECH-DEBT.md ([801c3c3](https://github.com/cearley/claude-session-index/commit/801c3c3e7a7890603d1ff59a5471123b36979feb))
* update TECH-DEBT.md's next-steps section ([b08678e](https://github.com/cearley/claude-session-index/commit/b08678e429957037f338540bd4409a30a443521d))
* update TECH-DEBT.md's next-steps section ([bc4287a](https://github.com/cearley/claude-session-index/commit/bc4287a33146aeada482766e0026df306c1ff0b0))
* widen A0b to strict typing checks and propose A0c typed records ([e4a996f](https://github.com/cearley/claude-session-index/commit/e4a996fa322e0ecc9aea74fa7e628050a774abbe))

## [1.0.0](https://github.com/cearley/claude-session-index/compare/v0.5.0...v1.0.0) (2026-12-18)


### ⚠ BREAKING CHANGES

* point session-search/session-analyze at the unified sessions CLI
* remove the direct-API `synthesize` command; cross-session synthesis now runs in-session through the session-index skill ([d351cce](https://github.com/cearley/claude-session-index/commit/d351cce7c800eda03641cdbe9a9dd6b46726f0a9))
* schema migrates to 10 tables (`PARSER_VERSION` 14) on first run; run `sessions index --force` to re-parse existing rows

### Features

* add friction signals (N8) ([ae50397](https://github.com/cearley/claude-session-index/commit/ae50397f804be138d9e526619b6653325f072405))
* add memory-workflow overhead report (N9) ([54fb809](https://github.com/cearley/claude-session-index/commit/54fb80927ffcb2e07a52b60da0bd2f00a66e792c))
* add PostCompact handler storing the compaction summary (S4) ([aa9ad66](https://github.com/cearley/claude-session-index/commit/aa9ad66c59a2720d804d81003023752f81bd0bcf))
* add session_events and sessions audit first-tool (N7) ([00ca610](https://github.com/cearley/claude-session-index/commit/00ca61092a58fa07ffa84fe42509a0ab9fba6c66))
* add sessions activity (active time by day/project) (N5) ([681faf1](https://github.com/cearley/claude-session-index/commit/681faf17d8b0650891bcba3f686b9aca5460a455))
* add sessions cost (N4) ([edc8f02](https://github.com/cearley/claude-session-index/commit/edc8f02cc7a13a736a39d71a8974b362a00482ae))
* add sessions resume, serving UC5 (N3) ([3d7acd7](https://github.com/cearley/claude-session-index/commit/3d7acd7aa5cf55c07aed13d95afd789523cc3158))
* break down analytics by env/model/skill/MCP server, add cost (S2) ([b5d54d3](https://github.com/cearley/claude-session-index/commit/b5d54d35d6997b2a25a358fc96832f092ffb0061))
* configure real clients, fall back to default_client (F7 wrap-up) ([8e3eea0](https://github.com/cearley/claude-session-index/commit/8e3eea0667a1f28cc7c7c83e64fd84127638f105))
* flag automated sessions, excluded by default (N6) ([e4770ea](https://github.com/cearley/claude-session-index/commit/e4770ea679ccbe77c39905be84c402e8ecde8f84))
* index Claude's replies and compaction summaries for search (N1) ([3c39fc8](https://github.com/cearley/claude-session-index/commit/3c39fc8965d1afd0ca7fb8091f33c5ba3f868d5c))
* **indexer:** add parser_version and a session_id collision warning (F0) ([73dadc4](https://github.com/cearley/claude-session-index/commit/73dadc416b8cf40f43b58132986e458904f858d5))
* **indexer:** compute active_minutes and active_days, not just wall-clock span (F4) ([01199ce](https://github.com/cearley/claude-session-index/commit/01199ce932c49c63da7de5817c6696e42ae70f04))
* model/exchange-count accuracy via session_models (F6) ([ac82345](https://github.com/cearley/claude-session-index/commit/ac82345fd95705265bbbd9d803c9a4e09a870e41))
* promote Project to a real entity, capture cwd/branch/version/entrypoint (F5) ([c99d955](https://github.com/cearley/claude-session-index/commit/c99d955ef54a69ee56ae501f27075c9077f554af))
* track Agent/Skill/slash-command use and detect real compaction (F2, F3) ([263fc03](https://github.com/cearley/claude-session-index/commit/263fc03416222bcb8a3b1276d033088683403f3b))
* track files touched per session (N2) ([dc5df61](https://github.com/cearley/claude-session-index/commit/dc5df617c6c8c0d520191c71db7b93e03c7d79c7))
* unify noise/text cleaning into session_index/text.py (F1) ([d89d19f](https://github.com/cearley/claude-session-index/commit/d89d19fdde7de3e76e2ddfabde01d9084df7ac66))
* write machine properly, auto-derive tags, drop direct-API synthesize (F7) ([d351cce](https://github.com/cearley/claude-session-index/commit/d351cce7c800eda03641cdbe9a9dd6b46726f0a9))


### Bug Fixes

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
