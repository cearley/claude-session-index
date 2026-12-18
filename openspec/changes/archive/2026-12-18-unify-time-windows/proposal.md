## Why

Group D1 of the v1.0.0 spec gaps (`openspec/changes/archive/2026-12-18-baseline-v1-specs/proposal.md`, "Gaps noted while writing"). The period flags behave differently from one command to the next:

- ✔ `analytics --week/--month` and `find --week/--days` compare a naive *local* cutoff against UTC timestamps, so the window is off by the local UTC offset. `cost` and `friction` already use UTC.
- ✔ `--days 0` means "all time" on `cost`, `friction`, `report memory` and `find`, because 0 is falsy and the filter is skipped.
- `cost`, `friction`, `find` and `analytics` filter on a session's *start* time, while `report memory` filters on its *last activity*.
- `analytics --week --month` is accepted and `--week` silently wins.
- `activity --by` accepts any value and silently falls back to `day`.

## What Changes

Decided with the user on 2026-12-18:

- **One window rule:**
  - Every period filter (`--week`, `--month`, `--days N` on `find`, `analytics`, `cost`, `friction` and `report memory`) counts a session that was *active* in the window: its last activity (`end_time`, else `start_time`) is on or after the cutoff.
  - The cutoff is computed in UTC, the form timestamps are stored in.
  - A session started 10 days ago and last worked on yesterday now shows up under `--week` everywhere.
- **`--days` must be ≥ 1.** `--days 0` or a negative value is a usage error (exit 2). Leaving `--days` out still gives each command's default.
- **`analytics --week` and `--month` are mutually exclusive**, as on `cost`. Help text says "active in the last 7/30 days", not "this week/month".
- **`activity --by` takes only** `day`, `project` or both, comma-separated. Anything else is a usage error.
- The analytics tool-trend cutoffs are computed in UTC. Their bucketing and filters are left for D2.
- Tests cover `activity --from/--to/--last-week`.

**Behavior change:** this is a fix, not marked breaking. Its effects:
- `cost`, `friction`, `find` and `analytics` numbers for a window can go up, because sessions that started before the window but were active in it are now included.
- Scripts that relied on `--days 0` meaning "all time" now get a usage error that says to leave out `--days`.

## Capabilities

### Modified Capabilities

- `activity-reporting`:
  - ADDED: Period flags share one window rule.
  - MODIFIED: sessions analytics overview; sessions activity groups by day, project or both; sessions activity reports a date range.
- `usage-signals`:
  - REMOVED "Cost can be limited to a recent period", replaced by the ADDED "Cost can be limited to a recently active period".
  - MODIFIED: Friction report counts sessions with each signal.

## Out of scope

- The analytics daily trend and tool trends ignoring filters, and their start-time bucketing (D2).
- `find --date`, which is a calendar-date match on start time, not a period.

## Impact

- Code: `session_index/search.py` (`LAST_ACTIVE`, `period_cutoff`), `analyzer.py`, `cli.py`.
- Tests: new `tests/test_time_windows.py`. Two existing tests are renamed to say "last activity".
