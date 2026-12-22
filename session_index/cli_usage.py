"""The `sessions` handlers for the usage totals: `cost`, `friction`, `tools`, `skills` and `files` (moved out of
`cli.py` in A2 group 0; with `find`, the handlers that take `--agents`, A2 D7). `cli.HANDLERS` registers them; each
maps its namespace to its args record on its first line, as every `_cmd_*` handler does.
"""

from __future__ import annotations

import argparse
import sys

try:
    from . import config, records, skill_inventory
    from .cli_tables import print_cost_table, print_friction_table
    from .records import FileMatch, SessionFile
    from .search import SessionSearch
    from .search_filters import period_cutoff
except ImportError:
    import config
    import records
    import skill_inventory
    from cli_tables import print_cost_table, print_friction_table
    from records import FileMatch, SessionFile
    from search import SessionSearch
    from search_filters import period_cutoff


def cost_since(days: int | None, *, week: bool = False, month: bool = False) -> str | None:
    """Resolve --week/--month/--days into a UTC cutoff (search_filters.period_cutoff)."""
    days = days or (7 if week else 30 if month else None)
    return period_cutoff(days) if days else None


def cmd_cost(args: argparse.Namespace) -> None:
    a = records.args_as(records.CostArgs, args)
    searcher = SessionSearch(db_path=a.db_path, agents=a.agents)
    searcher.connect()
    try:
        price_table = config.get_price_table()
        group = records.CostGrouping(a.by)
        since = cost_since(a.days, week=a.week, month=a.month)
        rows = searcher.cost(by=group, since=since, include_automated=a.include_automated, price_table=price_table)
        if not rows:
            print("No token usage in range.")
            return
        print_cost_table(rows, group, show_cost=bool(price_table))
    finally:
        searcher.close()


def cmd_friction(args: argparse.Namespace) -> None:
    a = records.args_as(records.FrictionArgs, args)
    searcher = SessionSearch(db_path=a.db_path, agents=a.agents)
    searcher.connect()
    try:
        group = records.FrictionGrouping(a.by)
        rows = searcher.friction(by=group, since=cost_since(a.days), include_automated=a.include_automated)
        if not rows:
            print("No sessions in range.")
            return
        print_friction_table(rows, group)
    finally:
        searcher.close()


def cmd_tools(args: argparse.Namespace) -> None:
    a = records.args_as(records.ToolsArgs, args)
    searcher = SessionSearch(db_path=a.db_path, agents=a.agents)
    searcher.connect()
    try:
        if a.tool_name:
            print(f"\n🔧 Sessions using '{a.tool_name}'\n")
            for r in searcher.sessions_using_tool(a.tool_name):
                sid = r.session_id[:8]
                title = r.title_display or r.title or "(unnamed)"
                print(f"  ◆ {sid} · {r.tool_name} ×{r.use_count}  {title}")
        else:
            print("\n🔧 Top tools across all sessions\n")
            for t in searcher.top_tools():
                print(f"  {t.tool_name:25s}  {t.total:>6d} uses  ({t.session_count} sessions)")
    finally:
        searcher.close()


def cmd_skills(args: argparse.Namespace) -> None:
    a = records.args_as(records.SkillsArgs, args)
    if a.retired and a.skill_name:
        print("sessions skills: give a skill name or --retired, not both", file=sys.stderr)
        sys.exit(2)
    searcher = SessionSearch(db_path=a.db_path, agents=a.agents)
    searcher.connect()
    try:
        if a.retired:
            print(
                "\n".join(
                    skill_inventory.report(skill_inventory.retired(searcher.db, a.projects_dirs, agents=a.agents))
                )
            )
            return
        if a.skill_name:
            print(f"\n🧩 Sessions using '{a.skill_name}'\n")
            for r in searcher.sessions_using_skill(a.skill_name):
                sid = r.session_id[:8]
                title = r.title_display or r.title or "(unnamed)"
                print(f"  ◆ {sid} · {r.skill_name} ({r.source}) ×{r.use_count}  {title}")
        else:
            print("\n🧩 Top skills/slash-commands across all sessions\n")
            for t in searcher.top_skills():
                print(f"  {t.skill_name:30s} ({t.source:5s})  {t.total:>5d} uses  ({t.session_count} sessions)")
    finally:
        searcher.close()


def cmd_files(args: argparse.Namespace) -> None:
    a = records.args_as(records.FilesArgs, args)
    if not a.path and not a.session:
        print("Give a path substring or --session <ID>.", file=sys.stderr)
        sys.exit(2)
    searcher = SessionSearch(db_path=a.db_path, agents=a.agents)
    searcher.connect()
    session_id = None
    files: list[SessionFile] = []
    matches: list[FileMatch] = []
    try:
        if a.session:
            session_id = searcher.resolve_session_prefix(a.session)
            files = searcher.files_in_session(session_id) if session_id else []
        else:
            matches = searcher.sessions_touching_path(a.path, limit=a.limit, include_automated=a.include_automated)
    finally:
        searcher.close()
    if not files and not matches:
        print("No matching files.")
    elif session_id:
        _print_session_files(session_id, files)
    else:
        _print_file_matches(a.path or "", matches)  # no --session, so a path was given


def _print_session_files(session_id: str, results: list[SessionFile]) -> None:
    print(f"\n📄 Files touched in {session_id[:8]}\n")
    for r in results:
        print(f"  {r.op:12s}  ×{r.count:<3d}  {r.path}")


def _print_file_matches(path: str, results: list[FileMatch]) -> None:
    print(f"\n📄 {len(results)} matches for '{path}'\n")
    for r in results:
        sid = r.session_id[:8]
        title = r.title_display or r.title or "(unnamed)"
        date = r.start_time[:10] if r.start_time else ""
        print(f"  ◆ {sid} · {date} · {r.op} ×{r.count}  {r.path}")
        print(f"    {title}")
