## Why

The v1.0.0 baseline review (`openspec/changes/archive/2026-12-18-baseline-v1-specs/proposal.md`, "Gaps noted while writing") found several search and session-ID lookup bugs:

- `sessions search ""` (or a blank query) crashes with an uncaught FTS5 syntax error.
- `files --session` and `index --session` need the full session ID, though the CLI usage example and CLAUDE.md pass a prefix.
- An ambiguous ID prefix silently picks an arbitrary match.
- `sessions files` with no arguments lists every file under the header `matches for 'None'`.
- `_` and `%` act as SQL wildcards in `files`, `find --file`, `audit --match` and `report memory`.

## What Changes

- An empty or whitespace-only search query is rejected with a usage error (exit 2) instead of crashing.
- One shared session-ID resolver serves `context`, `topics`, `files --session` and `index --session`. A prefix that matches more than one session is an error that lists the candidates (exit 1), rather than an arbitrary pick.
- `index --session` accepts a prefix, resolved against transcript filenames, with an exact filename match preferred.
- Path and tool-name substrings in `files`, `find --file`, `audit first-tool --match` and `report memory` match literally: `%` and `_` are no longer wildcards. Matching stays case-insensitive for ASCII letters, as before (now stated in the spec).
- `sessions files` with neither a path nor `--session` is a usage error (exit 2).

None of this is breaking. Every input that worked before gives the same result, except a prefix that was silently ambiguous, which now errors.

## Capabilities

### Modified Capabilities

- `session-search`: empty-query handling; the prefix requirement now covers every ID-taking command and ambiguity.
- `files-touched`: literal substring matching, the no-argument usage error, prefix support for `--session`.
- `session-indexing`: `index --session` accepts a prefix.
- `event-log-audit`: `--match` is a literal substring.

`usage-signals` gets no delta: `report memory` hard-codes `basic-memory`, which has no wildcard characters, so escaping it changes nothing anyone can see. It shares the escaping helper anyway.

## Out of scope

- Terms split across roles not matching (needs an FTS table redesign; deferred).
- The other LIKE filters on `find` (`--tool`, `--agent`, `--skill`, `--project`, `--client`, `--branch`, `--env`). Their values rarely contain `%`/`_`. Left for the cross-command consistency changes (D1/D2).

## Impact

- Code: `session_index/search.py`, `analyzer.py`, `indexer.py`, `cli.py`.
- Docs: CLAUDE.md's `index --session` example stays correct (a prefix now works).
