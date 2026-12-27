## 1. Spec

- [x] 1.1 Write deltas and validate with `openspec validate fix-search-and-id-lookup --strict`

## 2. Empty search query

- [x] 2.1 Test: `sessions search ""` and `sessions search "   "` exit 2 with `Search query is empty.` on stderr
- [x] 2.2 Test: `SessionSearch.search("")` returns `[]`
- [x] 2.3 Implement

## 3. Shared session-ID resolution

- [x] 3.1 Test: an ambiguous prefix raises `AmbiguousSessionId` from `resolve_session_prefix`
- [x] 3.2 Test: `topics`/`context` with an ambiguous prefix exit 1 and list the candidates
- [x] 3.3 Test: `%`/`_` in a prefix are literal
- [x] 3.4 Test: `files --session <prefix>` lists that session's files
- [x] 3.5 Test: `index --session <prefix>` indexes the matching transcript; ambiguous filename prefix errors
- [x] 3.6 Implement; route `get_context` through the shared resolver

## 4. Literal substring matching

- [x] 4.1 Test: `files` with `%`/`_` in the substring matches literally
- [x] 4.2 Test: `find --file` likewise
- [x] 4.3 Test: `audit first-tool --match` with `_` matches literally
- [x] 4.4 Implement a shared LIKE-escaping helper; apply to `report memory` too

## 5. files with no arguments

- [x] 5.1 Test: `sessions files` exits 2 with a usage message
- [x] 5.2 Implement

## 6. Wrap-up

- [x] 6.1 Update the CLI usage text if needed
- [x] 6.2 `uv run pytest` green; `just lint` on touched files
