# Design

## Context

See proposal.md for the motivation. Today `just lint [files]` runs five checkers (ruff check, ruff format,
pyright, pylint, complexipy) on the given files, or on `just changed` (files touched since `lint_baseline :=
old-history`), and fails if any checker reports anything. Package-wide totals on `main` (old-history):

| Checker | Findings | Mostly |
|---|---|---|
| pyright | 148 | 55 implicit-Optional defaults, 59 `self.conn` possibly None, 29 related argument types |
| ruff | 70 | `too-many-*` size rules, 14 PLR2004, 2 bare `except`, 2 `try-except-pass`, 1 md5, 1 `zip` without `strict` |
| pylint | 5 | C0302 too-many-lines |
| complexipy | 10 functions | see TECH-DEBT.md |

A whole-package `just lint` takes about 4 s. With the strict settings of D8, pyright reports 1,793 errors
(measured on `old-history` during implementation; the 207 first written here was a miscount), mostly
`reportUnknown*` from untyped dicts and `sqlite3.Row`s, and ruff `ANN` adds 68 (46 unannotated arguments, 17
missing public return types; no explicit `Any`).

## Decisions (for approval)

**D1. Keys without line numbers, compared as a multiset.** A finding's key is (file, checker, rule, message),
with line and column numbers dropped from both. The baseline stores each key with its count. A finding is new
when its key's count in the current run is higher than in the baseline. So moving code doesn't count as new, a
second instance of an existing problem does, and a fix plus an unrelated new finding of the same rule and message
in the same file cancel out. That's accepted: it needs the same message text in the same file.

**D2. complexipy compares scores, not presence.** Its key is (file, function); the value is the score. It fails
when a function is over the threshold and either isn't in the baseline or scores higher than its baseline value.
A lower score passes, and the next `just lint-baseline` records it.

**D3. Whole package by default.** With a ratchet, linting everything costs about 4 s and catches findings that
moving code into an untouched file would otherwise hide. `just lint <files>` still limits the run; `changed` and
`lint_baseline` go.

**D4. The baseline only shrinks, and that's checked.** `just lint-baseline` refuses to write a baseline that adds
a key or raises a count or score unless given `--allow-growth`, and a growth is visible in the PR diff of
`lint-baseline.json`. Formatting (ruff format) isn't ratcheted: it has no pre-existing findings and stays strict.

**D5. Machine-readable output.** ruff `--output-format json`, pyright `--outputjson`, pylint
`--output-format=json`, complexipy `--output-format json`. `scripts/lint_ratchet.py` (stdlib) normalizes them to
keys, compares against the baseline, and prints only the new findings (with line numbers, from the current
run), then one summary line per checker. Paths are stored relative to the repo root.

**D6. The connected accessor.** `SessionSearch` and `SessionIndexer` get a `db` property returning the
connection, which raises `RuntimeError("… not connected; call connect() first")` when `conn` is None. Call sites
use `self.db`. `conn` stays a public attribute because tests and `analyzer._add_cost` assign it.

**D7. Rules.** PLR2004 is turned off in `pyproject.toml`: its 14 findings are well-known numbers, and naming them
would add noise, not meaning. md5 is a content hash, so `hashlib.md5(…, usedforsecurity=False)`. The two
`topic_capture.py` blocks catch `Exception`, never `BaseException`: a hook must not fail the user's turn, but it
mustn't swallow `KeyboardInterrupt`/`SystemExit` either. Each gets a one-line reason. The `zip(parsed,
parsed[1:])` in `parsing.py` becomes `itertools.pairwise(parsed)`, which says what it means.

**D8. Strict typing, ratcheted.** The aim is well-typed code that maps to Rust. pyright's `typeCheckingMode`
becomes `strict`, keeping the two `report*` overrides, and ruff selects `ANN` (so `ANN401` bans explicit `Any`).
Their current findings go into the baseline, and the mechanical ones are fixed in step 2 (implicit Optional,
D6), so new code is fully typed while old code improves item by item. mypy isn't added: pyright is already
pinned, and two type checkers would disagree at the edges. basedpyright's `reportAny` isn't adopted either; the
remaining `Any`s come from `dict`/`Row`, which A0c removes.

**D9. Rust-mappable conventions, stdlib only.** `docs/TYPES.md` records the mapping that review checks and
the linters can't. `@dataclass(frozen=True, slots=True, kw_only=True)` maps to a `struct`. `class X(str, Enum)`
maps to an `enum` (`StrEnum` needs Python 3.11, and the floor is 3.10). A union of dataclasses with a `Literal`
tag field maps to an enum with data, and `X | None` maps to `Option<X>`. No `Any`, and no mixed-value dicts in
APIs. Explicit `to_json`/`from_json` at the JSON boundary stand in for `serde`. Pydantic and msgspec were
considered and rejected: each would be the package's first runtime dependency (§4.0's zero-dependency rule), and
dataclasses map to Rust structs just as directly.

## Risks / Trade-offs

- [The ratchet hides old findings, so nobody fixes them] → The per-function plan in TECH-DEBT.md and the
  "refactor before you extend" rule give each one an owner. `just lint --all` keeps them visible.
- [Checker output formats change with a version bump] → The versions stay pinned in the justfile. Bumping one
  means regenerating the baseline in the same commit, with `--allow-growth` if the new version finds more.
- [Message text includes identifiers, so a rename looks like a new finding] → Accepted. The rename's commit
  regenerates the baseline (no growth, so no flag needed).
