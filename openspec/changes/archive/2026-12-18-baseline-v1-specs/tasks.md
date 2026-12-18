## 1. Write spec deltas

- [x] 1.1 session-indexing
- [x] 1.2 transcript-text-cleaning
- [x] 1.3 session-metadata
- [x] 1.4 session-search
- [x] 1.5 files-touched
- [x] 1.6 activity-reporting
- [x] 1.7 session-resume
- [x] 1.8 event-log-audit
- [x] 1.9 usage-signals
- [x] 1.10 automated-sessions
- [x] 1.11 topic-capture
- [x] 1.12 multi-projects-dir: drifted (env label display); MODIFIED delta written

## 2. Verify

- [x] 2.1 `openspec validate baseline-v1-specs --strict` passes
- [x] 2.2 Independent review: every scenario matches its cited test or code; nothing duplicates docs/DOMAIN.md
- [x] 2.3 Fill in "Gaps noted while writing" in proposal.md

## 3. Archive

- [x] 3.1 User reviews the change
- [x] 3.2 `openspec archive baseline-v1-specs`, then `openspec validate --specs`
- [x] 3.3 Commit locally: `docs: add OpenSpec baseline specs for v1.0.0`
