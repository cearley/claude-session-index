## 1. Spec
- [x] 1.1 Deltas; `openspec validate unify-time-windows --strict`
## 2. Tests first
- [x] 2.1 --days < 1 rejected on cost, friction, report memory, find
- [x] 2.2 Last-activity basis on find, cost, friction, analytics
- [x] 2.3 UTC cutoff (local time 8 hours behind UTC)
- [x] 2.4 analytics --week/--month exclusive; activity --by validated
- [x] 2.5 activity --from/--to/--last-week coverage
## 3. Implement
- [x] 3.1 search.LAST_ACTIVE + search.period_cutoff used by find, cost, friction, report memory, analytics
- [x] 3.2 CLI argument types and the mutually exclusive group
## 4. Wrap-up
- [x] 4.1 `uv run pytest` green; `just lint` on touched files (no new findings)
