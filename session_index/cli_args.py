"""The `sessions` argument parser (typed-boundaries D4): `build_parser` and the argparse `type=` functions.

`cli.main()` passes the handler for each subcommand, keyed by its name ("audit first-tool" and "report memory"
for the nested ones, "archive status", "archive verify" and "doctor format").
"""

import argparse
from collections.abc import Callable, Mapping, Sequence

try:
    from . import records
except ImportError:
    import records

_Handlers = Mapping[str, Callable[[argparse.Namespace], None]]
_AddParser = Callable[..., argparse.ArgumentParser]  # a subparsers action's add_parser


class _StoreTuple(argparse.Action):
    """Store a `nargs` option's list as a tuple, the argument records' sequence type."""

    def __call__(
        self,
        parser: argparse.ArgumentParser,  # noqa: ARG002 -- argparse's signature
        namespace: argparse.Namespace,
        values: str | Sequence[object] | None,
        option_string: str | None = None,  # noqa: ARG002
    ) -> None:
        setattr(namespace, self.dest, tuple(values) if isinstance(values, list) else values)


def _add_agents_flag(sp: argparse.ArgumentParser, help_text: str) -> None:
    """`--agents` (A2 D7): add the subagent transcripts' rows to their sessions'. Without it, sessions' own only."""
    sp.add_argument("--agents", action="store_true", help=help_text)


def _at_least_one(value: str, hint: str = "") -> int:
    """A whole number of at least 1; `hint` follows the error."""
    try:
        n = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"invalid int value: {value!r}") from None
    if n < 1:
        raise argparse.ArgumentTypeError(f"must be at least 1 (got {n}){hint}")
    return n


def _positive_days(value: str) -> int:
    """argparse type for --days: a whole number of days, at least 1."""
    return _at_least_one(value, "; omit --days for no cutoff")


def _activity_grouping(value: str) -> tuple[records.ActivityDim, ...]:
    """argparse type for activity --by: day, project, or both comma-separated."""
    parts = value.split(",")
    if not value or not set(parts) <= {d.value for d in records.ActivityDim} or len(set(parts)) != len(parts):
        raise argparse.ArgumentTypeError(f"{value!r}: use day, project, or day,project")
    return tuple(records.ActivityDim(p) for p in parts)


def build_parser(handlers: _Handlers) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sessions",
        description="Search and analyze your Claude Code sessions",
        usage='sessions "query" | sessions <command> [options]',
    )
    parser.add_argument("--db-path", type=str, default=None, help="Path to sessions.db (overrides config)")
    parser.add_argument(
        "--projects-dir",
        action="append",
        dest="projects_dirs",
        metavar="PATH",
        help="Projects directory to index (repeatable; overrides config)",
    )

    subparsers = parser.add_subparsers(dest="command")

    _add_search_parsers(subparsers.add_parser, handlers)
    _add_find_parser(subparsers.add_parser, handlers)
    _add_usage_parsers(subparsers.add_parser, handlers)
    _add_footprint_parser(subparsers.add_parser, handlers)
    _add_hooks_parser(subparsers.add_parser, handlers)
    _add_postmortem_parser(subparsers.add_parser, handlers)
    _add_time_parsers(subparsers.add_parser, handlers)
    _add_signal_parsers(subparsers.add_parser, handlers)
    _add_audit_parsers(subparsers.add_parser, handlers)
    _add_index_parsers(subparsers.add_parser, handlers)
    _add_admin_parsers(subparsers.add_parser, handlers)

    return parser


def _add_search_parsers(add_parser: _AddParser, handlers: _Handlers) -> None:
    """`search`, `context`, `analytics` and `recent`."""
    # search (also the default when no subcommand given)
    sp = add_parser("search", help="Full-text search")
    sp.add_argument("query", help="Search query")
    sp.add_argument("-n", "--limit", type=int, default=20)
    sp.add_argument("--context", action="store_true", help="Show conversation exchanges inline")
    sp.add_argument("--mine", action="store_true", help="Search only your own messages")
    sp.add_argument("--claude", action="store_true", help="Search only Claude's replies")
    sp.add_argument("--include-automated", action="store_true", help="Include scratch/SDK/near-empty sessions")
    sp.set_defaults(func=handlers["search"])

    # context
    sp = add_parser("context", help="Conversation context for a session")
    sp.add_argument("session_id", help="Session ID (full or prefix)")
    sp.add_argument("query", nargs="?", default=None, help="Filter to matching exchanges")
    sp.add_argument("-n", "--limit", type=int, default=10, help="Max exchanges")
    sp.set_defaults(func=handlers["context"])

    # analytics
    sp = add_parser("analytics", help="Session analytics")
    sp.add_argument("--client", help="Filter by client")
    sp.add_argument("--project", help="Filter by project")
    period = sp.add_mutually_exclusive_group()
    period.add_argument("--week", action="store_true", help="Sessions active in the last 7 days")
    period.add_argument("--month", action="store_true", help="Sessions active in the last 30 days")
    sp.add_argument(
        "--env", metavar="ENV", help='Environment name as shown in env:<name>, a config dir path, or "current"'
    )
    sp.add_argument("--include-automated", action="store_true", help="Include scratch/SDK/near-empty sessions")
    sp.set_defaults(func=handlers["analytics"])

    # recent
    sp = add_parser("recent", help="Recent sessions")
    sp.add_argument("n", nargs="?", type=int, default=10)
    sp.add_argument(
        "--env", metavar="ENV", help='Environment name as shown in env:<name>, a config dir path, or "current"'
    )
    sp.add_argument("--include-automated", action="store_true", help="Include scratch/SDK/near-empty sessions")
    sp.set_defaults(func=handlers["recent"])


def _add_find_parser(add_parser: _AddParser, handlers: _Handlers) -> None:
    """`find`."""
    # find
    sp = add_parser("find", help="Filter sessions")
    sp.add_argument("--client", help="Filter by client")
    sp.add_argument("--tag", help="Filter by tag")
    sp.add_argument("--tool", help="Filter by tool used")
    sp.add_argument("--agent", help="Filter by agent used")
    sp.add_argument("--skill", help="Filter by skill/slash-command used")
    sp.add_argument("--file", help="Filter by file path touched (substring)")
    sp.add_argument("--date", help="Filter by date (YYYY-MM-DD)")
    window = sp.add_mutually_exclusive_group()
    window.add_argument("--week", action="store_true", help="Sessions active in the last 7 days")
    window.add_argument("--days", type=_positive_days, help="Sessions active in the last N days")
    sp.add_argument("--project", help="Filter by project")
    sp.add_argument("--exclude-project", help="Exclude a project from results")
    sp.add_argument("--compacted", action="store_true", help="Only compacted sessions")
    sp.add_argument(
        "--env", metavar="ENV", help='Environment name as shown in env:<name>, a config dir path, or "current"'
    )
    sp.add_argument("--include-automated", action="store_true", help="Include scratch/SDK/near-empty sessions")
    sp.add_argument("-n", "--limit", type=int, default=20)
    _add_agents_flag(sp, "--file also matches files a session's subagents touched")
    sp.set_defaults(func=handlers["find"])


def _add_usage_parsers(add_parser: _AddParser, handlers: _Handlers) -> None:
    """`tools`, `skills`, `files` and `agents`."""
    # tools
    sp = add_parser("tools", help="Tool usage")
    sp.add_argument("tool_name", nargs="?", help="Specific tool")
    _add_agents_flag(sp, "Also count subagents' calls, as their sessions'")
    sp.set_defaults(func=handlers["tools"])

    # skills
    sp = add_parser("skills", help="Skill/slash-command usage")
    sp.add_argument("skill_name", nargs="?", help="Specific skill or slash command")
    sp.add_argument("--retired", action="store_true", help="Those used before with no definition on disk now")
    _add_agents_flag(sp, "Also count subagents' calls, as their sessions'")
    sp.set_defaults(func=handlers["skills"])

    # files
    sp = add_parser("files", help="Files touched")
    sp.add_argument("path", nargs="?", help="File path substring")
    sp.add_argument("--session", metavar="ID", help="List files touched in one session")
    sp.add_argument("--include-automated", action="store_true", help="Include scratch/SDK/near-empty sessions")
    sp.add_argument("-n", "--limit", type=int, default=20)
    _add_agents_flag(sp, "Also list subagents' touches, as their sessions'")
    sp.set_defaults(func=handlers["files"])

    # agents (A2 D9)
    sp = add_parser("agents", help="A session's subagents as a tree")
    sp.add_argument("session", metavar="ID", help="Session ID or prefix")
    sp.set_defaults(func=handlers["agents"])


def _add_footprint_parser(add_parser: _AddParser, handlers: _Handlers) -> None:
    """`footprint` (A3 D9): one session, or `--by` across sessions. Each form's flags are checked by the handler,
    and `--top`'s default depends on the form, so it parses as None."""
    sp = add_parser("footprint", help="What filled a session's context, or sessions' by group (serves UC6)")
    sp.add_argument("session", nargs="?", metavar="ID", help="Session ID or prefix (or use --by)")
    sp.add_argument(
        "--by", choices=[e.value for e in records.FootprintGrouping], help="Rank pieces across sessions by group"
    )
    sp.add_argument(
        "--top",
        type=_at_least_one,
        metavar="N",
        help="Piece groups per segment (default 10), or with --by rows (default 20)",
    )
    sp.add_argument("--all", action="store_true", help="With a session: list every turn, not the largest growths")
    period = sp.add_mutually_exclusive_group()
    period.add_argument("--week", action="store_true", help="With --by: sessions active in the last 7 days")
    period.add_argument("--month", action="store_true", help="With --by: sessions active in the last 30 days")
    period.add_argument("--days", type=_positive_days, help="With --by: sessions active in the last N days")
    sp.add_argument(
        "--include-automated", action="store_true", help="With --by: include scratch/SDK/near-empty sessions"
    )
    _add_agents_flag(sp, "With --by: also count subagents' pieces, as their sessions'")
    sp.set_defaults(func=handlers["footprint"])


def _add_hooks_parser(add_parser: _AddParser, handlers: _Handlers) -> None:
    """`hooks` (A4 D6)."""
    sp = add_parser("hooks", help="What each hook did: runs, blocks, errors (serves UC6)")
    sp.add_argument(
        "--name", metavar="HOOK", help="One hook (PreToolUse:Bash) or event (PreToolUse), with sessions and commands"
    )
    sp.add_argument("--top", type=_at_least_one, metavar="N", help="With --name: sessions listed (default 20)")
    period = sp.add_mutually_exclusive_group()
    period.add_argument("--week", action="store_true", help="Sessions active in the last 7 days")
    period.add_argument("--month", action="store_true", help="Sessions active in the last 30 days")
    period.add_argument("--days", type=_positive_days, help="Sessions active in the last N days")
    sp.add_argument("--include-automated", action="store_true", help="Include scratch/SDK/near-empty sessions")
    _add_agents_flag(sp, "Also count subagents' hook runs and blocks, as their sessions'")
    sp.set_defaults(func=handlers["hooks"])


def _add_postmortem_parser(add_parser: _AddParser, handlers: _Handlers) -> None:
    """`postmortem` (A4 D7)."""
    sp = add_parser("postmortem", help="How a session's setup behaved: skills, hooks, blocks, context (serves UC6)")
    sp.add_argument("session", metavar="ID", help="Session ID or prefix")
    sp.set_defaults(func=handlers["postmortem"])


def _add_time_parsers(add_parser: _AddParser, handlers: _Handlers) -> None:
    """`activity` and `cost`."""
    # activity
    sp = add_parser("activity", help="Active time by day/project (serves UC3)")
    sp.add_argument("--week", action="store_true", help="Last 7 days")
    sp.add_argument("--last-week", action="store_true", help="The 7 days before that")
    sp.add_argument("--from", dest="from_date", metavar="DATE", help="Start date (YYYY-MM-DD)")
    sp.add_argument("--to", dest="to_date", metavar="DATE", help="End date (YYYY-MM-DD)")
    sp.add_argument("--by", default="day", type=_activity_grouping, help="Group by: day, project, or day,project")
    sp.add_argument(
        "--format", default="table", choices=[e.value for e in records.ActivityFormat], help="Output format"
    )
    sp.add_argument("--project", help="Filter by project")
    sp.add_argument("--client", help="Filter by client")
    sp.add_argument("--include-automated", action="store_true", help="Include scratch/SDK/near-empty sessions")
    sp.set_defaults(func=handlers["activity"])

    # cost
    sp = add_parser(
        "cost",
        help="Token usage and cache-hit-rate (N4); est. cost once price_table is set in config",
    )
    period = sp.add_mutually_exclusive_group()
    period.add_argument("--week", action="store_true", help="Last 7 days")
    period.add_argument("--month", action="store_true", help="Last 30 days")
    period.add_argument("--days", type=_positive_days, help="Sessions active in the last N days")
    sp.add_argument("--by", default="model", choices=[e.value for e in records.CostGrouping], help="Group by")
    sp.add_argument("--include-automated", action="store_true", help="Include scratch/SDK/near-empty sessions")
    _add_agents_flag(sp, "Also count subagents' tokens, in their sessions' buckets")
    sp.set_defaults(func=handlers["cost"])


def _add_signal_parsers(add_parser: _AddParser, handlers: _Handlers) -> None:
    """`friction` and `resume`."""
    # friction (N8)
    sp = add_parser("friction", help="Interrupts, tool errors, questions and corrections per project/skill")
    sp.add_argument("--by", default="project", choices=[e.value for e in records.FrictionGrouping], help="Group by")
    sp.add_argument("--days", type=_positive_days, help="Sessions active in the last N days")
    sp.add_argument("--include-automated", action="store_true", help="Include scratch/SDK/near-empty sessions")
    _add_agents_flag(sp, "Also count a signal any of a session's subagents had")
    sp.set_defaults(func=handlers["friction"])

    # resume
    sp = add_parser("resume", help="Where did we leave off, per project/branch")
    sp.add_argument("--project", help='Filter by project, or "." for the current folder')
    sp.add_argument("--branch", help="Filter by git branch")
    sp.add_argument("--include-automated", action="store_true", help="Include scratch/SDK/near-empty sessions")
    sp.add_argument("-n", "--limit", type=int, default=3)
    sp.set_defaults(func=handlers["resume"])


def _add_audit_parsers(add_parser: _AddParser, handlers: _Handlers) -> None:
    """The `audit` and `report` command groups, each with a required subcommand."""
    # audit (N7) -- questions answered from the ordered event log
    sp = add_parser("audit", help="Audit tool-call order across sessions")
    audit_sub = sp.add_subparsers(dest="audit_command", required=True)
    sp = audit_sub.add_parser("first-tool", help="Sessions whose first N tool calls never matched a tool name")
    sp.add_argument("--match", required=True, help="Tool name substring, e.g. basic-memory")
    sp.add_argument("--within", type=int, default=10, help="How many leading tool calls to check (default 10)")
    sp.add_argument("--before-edit", action="store_true", help="Only count tool calls before the first file edit")
    sp.add_argument("--project", help='Filter by project, or "." for the current folder')
    sp.add_argument("--include-automated", action="store_true", help="Include scratch/SDK/near-empty sessions")
    sp.add_argument("-n", "--limit", type=int, default=50)
    sp.set_defaults(func=handlers["audit first-tool"])

    # report (N9) -- workflow-overhead reports built from the ordered event log
    sp = add_parser("report", help="Workflow-overhead reports")
    report_sub = sp.add_subparsers(dest="report_command", required=True)
    sp = report_sub.add_parser("memory", help="basic-memory call count, share and early-call position per session")
    sp.add_argument("--days", type=_positive_days, default=30, help="Sessions active in the last N days (default 30)")
    sp.add_argument("--within", type=int, default=10, help="What counts as an early call (default: first 10)")
    sp.add_argument("--include-automated", action="store_true", help="Include scratch/SDK/near-empty sessions")
    sp.add_argument("-n", "--limit", type=int, default=20, help="Max sessions listed (default 20)")
    sp.set_defaults(func=handlers["report memory"])


def _add_index_parsers(add_parser: _AddParser, handlers: _Handlers) -> None:
    """`topics`, `stats` and `index`."""
    # topics
    sp = add_parser("topics", help="Topic timeline for a session")
    sp.add_argument("session_id", help="Session ID (full or prefix)")
    sp.set_defaults(func=handlers["topics"])

    # stats
    sp = add_parser("stats", help="Database overview")
    sp.set_defaults(func=handlers["stats"])

    # index
    sp = add_parser("index", help="Index sessions")
    sp.add_argument("--backfill", action="store_true", help="Re-index everything")
    sp.add_argument(
        "--force", action="store_true", help="Re-parse every session regardless of file hash or parser version"
    )
    sp.add_argument("--session", metavar="ID", help="Index a single session")
    sp.set_defaults(func=handlers["index"])


def _add_admin_parsers(add_parser: _AddParser, handlers: _Handlers) -> None:
    """The `archive` and `doctor` command groups, each with a required subcommand."""
    # archive (A1 D7)
    sp = add_parser("archive", help="The raw archive of session files")
    archive_sub = sp.add_subparsers(dest="archive_command", required=True)
    sp = archive_sub.add_parser("status", help="Sessions, files and sizes archived, and what needs attention")
    sp.set_defaults(func=handlers["archive status"])
    sp = archive_sub.add_parser("verify", help="Check every copy against its checksum and its unchanged source")
    sp.add_argument("--recompress", action="store_true", help="Then rewrite each multi-member copy as one member")
    sp.add_argument("--repair", action="store_true", help="Then recopy each flagged file whose source is unchanged")
    sp.set_defaults(func=handlers["archive verify"])

    # doctor (A5 D5)
    sp = add_parser("doctor", help="Health checks of the index")
    doctor_sub = sp.add_subparsers(dest="doctor_command", required=True)
    sp = doctor_sub.add_parser("format", help="Transcript-format values not in the known list")
    sp.add_argument("--all", dest="show_all", action="store_true", help="Also list acknowledged values")
    sp.add_argument(
        "--ack",
        nargs="*",
        action=_StoreTuple,
        metavar="VALUE",
        help="Mark every listed value reviewed, or only the named ones (kind:value when a value alone is ambiguous)",
    )
    sp.set_defaults(func=handlers["doctor format"])
