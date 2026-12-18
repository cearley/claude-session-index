# Tasks

Work is test-first: write each test, watch it fail, then implement. After each group, run `uv run pytest` (604
tests at the start of the change), check that CLI output doesn't change where code changed, get a code-reviewer
pass, and make one commit.

## 1. Ratchet (commit 1, `build:`)

- [ ] 1.1 Write `tests/test_lint_ratchet.py`: line-free keys, multiset comparison (a moved finding passes, a second
  instance fails), complexipy score comparison (new over-threshold function fails, higher score fails, lower
  passes), baseline growth refused without `--allow-growth`. Use captured JSON output from each checker as
  fixtures. Watch it fail.
- [ ] 1.2 Add `scripts/lint_ratchet.py` (stdlib) and make the tests pass.
- [ ] 1.3 Change the justfile: `lint` runs the checkers with JSON output on the whole package (or the given
  files) and passes the results to the ratchet; add `lint --all` and `lint-baseline`; remove `changed` and
  `lint_baseline`. Generate `lint-baseline.json` on `main`. Verify that `just lint` passes, that an injected new
  finding fails it, and that the local gate passes on an unrelated edit.
- [ ] 1.4 Update CLAUDE.md (Setup & Commands) and README if it names `just lint`'s behavior.

## 2. Strict typing checks (commit 2, `refactor:`)

- [ ] 2.1 Test the `db` accessor: using a searcher or indexer before `connect()` raises `RuntimeError` naming
  `connect()`. Watch it fail.
- [ ] 2.2 Add the accessor, switch call sites to `self.db`, and add `| None` to implicit-Optional defaults.
  Verify that the suite is green and the CLI comparison matches (same commands as A0 step 3, on a /tmp copy of the
  DB).
- [ ] 2.3 Switch pyright to `strict` and select ruff `ANN`. Regenerate the baseline with `--allow-growth` (the one
  intended growth; the PR shows it). Verify that an injected unannotated function and an injected `Any` both fail
  `just lint`.

## 3. Ruff rule decisions (commit 3, `chore:`)

- [ ] 3.1 Turn off PLR2004. Add `usedforsecurity=False` to the md5 call, `itertools.pairwise` in place of `parsing.py`'s `zip(parsed, parsed[1:])`, and narrow
  `topic_capture.py`'s two bare `except` to `except Exception` with a one-line reason. Verify that the
  topic-capture tests pass and the hook still exits 0 on a malformed payload. Regenerate the baseline.

## 4. Policies (commit 4, `docs:`)

- [ ] 4.1 Add the "refactor before you extend" ground rule to the roadmap's §4.0. Add the per-function plan to
  `docs/TECH-DEBT.md` (function, score, the item that refactors it).
- [ ] 4.2 Write `docs/TYPES.md` (D9), with one worked example: an existing dataclass (`schema.Step` or
  `parsing.TranscriptFacts`) and its Rust equivalent. Link it from CLAUDE.md. Mark A0b done.

## Workflow follow-up

- Open the PR (`--repo cearley/claude-session-index`), after asking before the push. Leave release PR #3 open.
- After the PR merges: archive this change and verify that `openspec/specs/code-quality-checks/spec.md` exists.
