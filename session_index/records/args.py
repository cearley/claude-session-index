"""The parsed `sessions` arguments (A0d D1, D2): one record per subcommand, built by `args_as`.

Each field has the type argparse produces for it: a `type=` function's return type, `str` for a `choices=`
option (the handler converts it to the enum), and `X | None` where the default is None. Every record also
carries the global options as `cli.main()` leaves them: `--projects-dir`'s list becomes a tuple there.
"""

from __future__ import annotations

from dataclasses import dataclass, fields
from pathlib import Path
from typing import TYPE_CHECKING, TypeVar

from .base import ActivityDim

if TYPE_CHECKING:
    import argparse

    from _typeshed import DataclassInstance

A = TypeVar("A", bound="DataclassInstance")

# The namespace keys argparse adds for routing, not as options: the subparser dests and set_defaults(func=).
DISPATCH_KEYS = frozenset({"command", "func", "archive_command", "audit_command", "report_command", "doctor_command"})


def args_as(cls: type[A], namespace: argparse.Namespace) -> A:
    """Build an argument record from a namespace whose keys, less DISPATCH_KEYS, are exactly its fields.

    Raises ValueError naming the missing and extra names otherwise. Values are passed through unconverted."""
    given = {k: v for k, v in vars(namespace).items() if k not in DISPATCH_KEYS}
    names = [f.name for f in fields(cls)]
    missing = [n for n in names if n not in given]
    extra = sorted(k for k in given if k not in names)
    problems = [f"{label} names {keys}" for label, keys in (("missing", missing), ("extra", extra)) if keys]
    if problems:
        raise ValueError(f"{cls.__name__}: {'; '.join(problems)}")
    return cls(**given)


@dataclass(frozen=True, slots=True, kw_only=True)
class SearchArgs:
    db_path: Path
    projects_dirs: tuple[Path, ...]
    query: str
    limit: int
    context: bool
    mine: bool
    claude: bool
    include_automated: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class ContextArgs:
    db_path: Path
    projects_dirs: tuple[Path, ...]
    session_id: str
    query: str | None
    limit: int


@dataclass(frozen=True, slots=True, kw_only=True)
class AnalyticsArgs:
    db_path: Path
    projects_dirs: tuple[Path, ...]
    client: str | None
    project: str | None
    project_id: str | None  # set from `--project .`, which then clears project
    week: bool
    month: bool
    env: str | None
    include_automated: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class RecentArgs:
    db_path: Path
    projects_dirs: tuple[Path, ...]
    n: int
    env: str | None
    include_automated: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class FindArgs:
    db_path: Path
    projects_dirs: tuple[Path, ...]
    client: str | None
    tag: str | None
    tool: str | None
    agent: str | None
    skill: str | None
    file: str | None
    date: str | None
    week: bool
    days: int | None
    project: str | None
    project_id: str | None  # set from `--project .`, which then clears project
    exclude_project: str | None
    compacted: bool
    env: str | None
    include_automated: bool
    limit: int
    agents: bool  # --agents (A2 D7): children's rows counted as their sessions'


@dataclass(frozen=True, slots=True, kw_only=True)
class ToolsArgs:
    db_path: Path
    projects_dirs: tuple[Path, ...]
    tool_name: str | None
    agents: bool  # --agents (A2 D7): children's rows counted as their sessions'


@dataclass(frozen=True, slots=True, kw_only=True)
class SkillsArgs:
    db_path: Path
    projects_dirs: tuple[Path, ...]
    skill_name: str | None
    retired: bool  # --retired (A4 D8): used names with no definition on disk
    agents: bool  # --agents (A2 D7): children's rows counted as their sessions'


@dataclass(frozen=True, slots=True, kw_only=True)
class FilesArgs:
    db_path: Path
    projects_dirs: tuple[Path, ...]
    path: str | None
    session: str | None
    include_automated: bool
    limit: int
    agents: bool  # --agents (A2 D7): children's rows counted as their sessions'


@dataclass(frozen=True, slots=True, kw_only=True)
class AgentsArgs:
    db_path: Path
    projects_dirs: tuple[Path, ...]
    session: str


@dataclass(frozen=True, slots=True, kw_only=True)
class FootprintArgs:
    db_path: Path
    projects_dirs: tuple[Path, ...]
    session: str | None  # the session form; exactly one of it and `by` (A3 D9)
    by: str | None  # a FootprintGrouping value: the across-sessions form
    all: bool  # --all: every turn, not the largest growths and the drops (session form)
    top: int | None  # --top: rows or piece groups shown; None picks the form's default (A3 D9)
    week: bool  # --week, --month, --days, --include-automated and --agents: the --by form
    month: bool
    days: int | None
    include_automated: bool
    agents: bool  # --agents (A2 D7): children's pieces counted as their sessions'


@dataclass(frozen=True, slots=True, kw_only=True)
class HooksArgs:
    db_path: Path
    projects_dirs: tuple[Path, ...]
    name: str | None  # --name: a hook name, or an event for all of its names (A4 D6)
    top: int | None  # --top: sessions listed with --name; None is the default
    week: bool
    month: bool
    days: int | None
    include_automated: bool
    agents: bool  # --agents (A2 D7): children's runs and blocks counted as their sessions'


@dataclass(frozen=True, slots=True, kw_only=True)
class PostmortemArgs:
    db_path: Path
    projects_dirs: tuple[Path, ...]
    session: str


@dataclass(frozen=True, slots=True, kw_only=True)
class ActivityArgs:
    db_path: Path
    projects_dirs: tuple[Path, ...]
    week: bool
    last_week: bool
    from_date: str | None
    to_date: str | None
    by: tuple[ActivityDim, ...]
    format: str  # an ActivityFormat value
    project: str | None
    project_id: str | None  # set from `--project .`, which then clears project
    client: str | None
    include_automated: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class CostArgs:
    db_path: Path
    projects_dirs: tuple[Path, ...]
    week: bool
    month: bool
    days: int | None
    by: str  # a CostGrouping value
    include_automated: bool
    agents: bool  # --agents (A2 D7): children's rows counted as their sessions'


@dataclass(frozen=True, slots=True, kw_only=True)
class FrictionArgs:
    db_path: Path
    projects_dirs: tuple[Path, ...]
    by: str  # a FrictionGrouping value
    days: int | None
    include_automated: bool
    agents: bool  # --agents (A2 D7): children's rows counted as their sessions'


@dataclass(frozen=True, slots=True, kw_only=True)
class ResumeArgs:
    db_path: Path
    projects_dirs: tuple[Path, ...]
    project: str | None
    project_id: str | None  # set from `--project .`, which then clears project
    branch: str | None
    include_automated: bool
    limit: int


@dataclass(frozen=True, slots=True, kw_only=True)
class AuditFirstToolArgs:
    db_path: Path
    projects_dirs: tuple[Path, ...]
    match: str
    within: int
    before_edit: bool
    project: str | None
    project_id: str | None  # set from `--project .`, which then clears project
    include_automated: bool
    limit: int


@dataclass(frozen=True, slots=True, kw_only=True)
class ReportMemoryArgs:
    db_path: Path
    projects_dirs: tuple[Path, ...]
    days: int
    within: int
    include_automated: bool
    limit: int


@dataclass(frozen=True, slots=True, kw_only=True)
class TopicsArgs:
    db_path: Path
    projects_dirs: tuple[Path, ...]
    session_id: str


@dataclass(frozen=True, slots=True, kw_only=True)
class StatsArgs:
    db_path: Path
    projects_dirs: tuple[Path, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class IndexArgs:
    db_path: Path
    projects_dirs: tuple[Path, ...]
    backfill: bool
    force: bool
    session: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class ArchiveStatusArgs:
    db_path: Path
    projects_dirs: tuple[Path, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class ArchiveVerifyArgs:
    db_path: Path
    projects_dirs: tuple[Path, ...]
    recompress: bool
    repair: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class DoctorFormatArgs:
    db_path: Path
    projects_dirs: tuple[Path, ...]
    show_all: bool
    ack: tuple[str, ...] | None  # None: list only; (): ack every listed row; else the named rows (D5)
