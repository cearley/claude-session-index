## Why

Group E from the baseline spec-gap triage (`openspec/changes/archive/2026-12-18-baseline-v1-specs/proposal.md`, "Doc drift" and "Tests"). Three DOMAIN.md passages no longer match the code. The test cited by the "Compaction topics not duplicated" scenario asserts something that's always true, so the spec marks the scenario untested.

## What Changes

- **DOMAIN.md, `session_topics.source`:** `compaction_summary` topics come from legacy `type: summary` entries *and* from user entries flagged `isCompactSummary`, not only the former.
- **DOMAIN.md, activity by day:** `_split_gap_across_days` lives in `parsing.py`, not on `SessionIndexer`.
- **DOMAIN.md, Tag:** tags have been auto-derived from skills and slash commands since F7. They are no longer "populated by nothing".
- **CLAUDE.md:** current test counts, and the hook list now includes `PostCompact`. The SessionEnd wording was already fixed in `fix-resume-and-topic-capture`.
- **`tests/test_hook_topics_survive_reindex.py`:** the compaction-topic test now indexes the session twice, then forces a re-parse, and asserts exactly one `compaction_summary` topic. With the dedupe check removed it fails (3 rows instead of 1).
- **session-indexing spec:** the scenario now cites that test.

No code changes.

## Out of scope

- Search terms split across roles (needs an FTS redesign), which was deferred at triage.
- `--env` substring matching (`--env current` with `~/.claude` also matches `~/.claude-*`), found in D2. It's a candidate for its own change.

## Impact

Docs and one test only.
