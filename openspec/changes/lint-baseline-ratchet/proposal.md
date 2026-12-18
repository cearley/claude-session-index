# Proposal

## Why

`just lint`, and the local Stop-hook gate that runs it, reports every finding in a touched file. Most of them
predate the change: about 148 pyright findings, 70 ruff findings, and 10 functions over complexipy's
threshold across `session_index/`. So a new finding looks the same as an old one. In practice each change ends
with a hand count of findings against the previous commit, and the gate gets waved off, which A0 did on every
step. Sooner or later a real new finding gets waved off too. A1 onward touches the same files, so this is
fixed first (Phase 4 item A0b, `docs/2026-12-tool-comparison-and-phase-4-roadmap.md` §4, proposed 2026-12-18).

## What Changes

Four steps, one commit each:

1. **Ratchet** (`build:`). `lint-baseline.json` records every current finding, keyed without line numbers.
   `just lint` checks the whole package and fails only on findings that aren't in the baseline, or on
   complexipy scores that rose. `just lint --all` still shows everything, and `just lint-baseline` rewrites the
   file. The checker versions, rules and thresholds don't change.
2. **Typing cleanup** (`refactor:`). Implicit-Optional defaults get `| None`, and `SessionSearch`/`SessionIndexer`
   get one "connected" accessor in place of possibly-None `self.conn` uses. This removes about 145 pyright findings.
3. **Ruff rule decisions** (`chore:`). Turn off PLR2004 (`magic-value-comparison`), make the md5 file hash
   `usedforsecurity=False`, and narrow or justify `topic_capture.py`'s two bare `except: pass`. The size rules
   stay on, under the ratchet.
4. **Complexity policy** (`docs:`). A "refactor before you extend" ground rule in the roadmap's §4.0, and a
   per-function plan in `docs/TECH-DEBT.md` naming the item that refactors each function over the threshold. No
   function is refactored in this change.

No runtime dependencies are added, and CLI output doesn't change.

## Capabilities

### New Capabilities
- `code-quality-checks`: what `just lint` checks, what counts as a new finding, and how the baseline changes.

### Modified Capabilities
None.

## Impact

- Tooling: `justfile` (`lint`, `lint-baseline`; `changed` and `lint_baseline` go). New: `lint-baseline.json` and
  `scripts/lint_ratchet.py` (stdlib only, run with the project's Python).
- The local Stop-hook gate (`.claude/scripts/test-gate.sh`, untracked) calls `just lint` and needs no change.
  It still lints only when package files changed.
- Code: type annotations and the connected accessor in `search.py`, `indexer.py`, `analyzer.py`, `cli.py`,
  `config.py`, `topic_capture.py`. The except-narrowing in `topic_capture.py` is the only runtime change
  besides the not-connected error message.
- Tests: `tests/test_lint_ratchet.py` for the ratchet's comparison logic, with checker output from fixtures (no
  network or `uvx` in the test run).
- Out of scope: refactoring any function over the complexity threshold (each one moves to the roadmap item named in
  TECH-DEBT.md), A1–A7, and the split-role search open item.
