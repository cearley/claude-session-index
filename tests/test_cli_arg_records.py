"""Typed CLI arguments (typed-boundaries D1-D3): each `_cmd_*` handler maps the parsed namespace to its
subcommand's record with `records.args_as` on its first line, and reads only the record after that.

Every subcommand's minimal command line, and `--project .` for the five commands that take it, is parsed by
the real parser, prepared the way `main()` prepares it, and mapped. The expected field sets come from the
parser's own options, so an option added without its record field, or the reverse, fails here."""

from __future__ import annotations

import argparse
import ast
import inspect
import types
import typing
from dataclasses import dataclass, fields
from pathlib import Path

import pytest

from session_index import cli, cli_args, records
from session_index.indexer import resolve_project_identity

GLOBAL_DESTS = {"db_path", "projects_dirs"}

# Each handler's key in cli.HANDLERS -> (minimal command line after `sessions`, the record it maps to).
MINIMAL = {
    "search": (["search", "webhook"], "SearchArgs"),
    "context": (["context", "a5b111c6"], "ContextArgs"),
    "analytics": (["analytics"], "AnalyticsArgs"),
    "recent": (["recent"], "RecentArgs"),
    "find": (["find"], "FindArgs"),
    "tools": (["tools"], "ToolsArgs"),
    "skills": (["skills"], "SkillsArgs"),
    "files": (["files"], "FilesArgs"),
    "agents": (["agents", "a5b111c6"], "AgentsArgs"),
    "footprint": (["footprint", "a5b111c6"], "FootprintArgs"),
    "hooks": (["hooks"], "HooksArgs"),
    "postmortem": (["postmortem", "a5b111c6"], "PostmortemArgs"),
    "activity": (["activity"], "ActivityArgs"),
    "cost": (["cost"], "CostArgs"),
    "friction": (["friction"], "FrictionArgs"),
    "resume": (["resume"], "ResumeArgs"),
    "audit first-tool": (["audit", "first-tool", "--match", "basic-memory"], "AuditFirstToolArgs"),
    "report memory": (["report", "memory"], "ReportMemoryArgs"),
    "topics": (["topics", "a5b111c6"], "TopicsArgs"),
    "stats": (["stats"], "StatsArgs"),
    "index": (["index"], "IndexArgs"),
    "archive status": (["archive", "status"], "ArchiveStatusArgs"),
    "archive verify": (["archive", "verify"], "ArchiveVerifyArgs"),
    "doctor format": (["doctor", "format"], "DoctorFormatArgs"),
}

PROJECT_COMMANDS = ["find", "analytics", "activity", "resume", "audit first-tool"]


# --- args_as -------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True)
class _Pair:
    alpha: str
    beta: int | None


def test_args_as_builds_record_from_matching_namespace() -> None:
    assert records.args_as(_Pair, argparse.Namespace(alpha="a", beta=2)) == _Pair(alpha="a", beta=2)


def test_args_as_drops_the_dispatch_keys() -> None:
    ns = argparse.Namespace(
        alpha="a", beta=None, command="x", func=print, archive_command="w", audit_command="y", report_command="z"
    )
    assert records.args_as(_Pair, ns) == _Pair(alpha="a", beta=None)


def test_args_as_names_missing_and_extra_names() -> None:
    with pytest.raises(ValueError, match=r"_Pair") as exc:
        records.args_as(_Pair, argparse.Namespace(alpha="a", gamma=1, delta=2))
    message = str(exc.value)
    assert "missing" in message
    assert "'beta'" in message
    assert "extra" in message
    assert "'gamma'" in message
    assert "'delta'" in message
    assert "'alpha'" not in message


def test_args_as_names_only_missing() -> None:
    with pytest.raises(ValueError, match=r"missing.*'beta'") as exc:
        records.args_as(_Pair, argparse.Namespace(alpha="a"))
    assert "extra" not in str(exc.value)


def test_args_as_converts_nothing() -> None:
    a = records.args_as(_Pair, argparse.Namespace(alpha=5, beta="7"))
    assert a.alpha == 5
    assert a.beta == "7"


# --- the parser's own shape ----------------------------------------------------------------------------


def _subparsers(parser: argparse.ArgumentParser) -> argparse._SubParsersAction[argparse.ArgumentParser] | None:  # pyright: ignore[reportPrivateUsage]
    return next((a for a in parser._actions if isinstance(a, argparse._SubParsersAction)), None)  # pyright: ignore[reportPrivateUsage]


def _leaf_parsers(parser: argparse.ArgumentParser, prefix: str = "") -> dict[str, argparse.ArgumentParser]:
    """Every subcommand's parser, keyed as cli.HANDLERS keys it ("audit first-tool" for a nested one)."""
    sub = _subparsers(parser)
    if sub is None:
        return {prefix: parser}
    leaves: dict[str, argparse.ArgumentParser] = {}
    for name, child in sub.choices.items():
        leaves.update(_leaf_parsers(child, f"{prefix} {name}".strip()))
    return leaves


def _all_parsers(parser: argparse.ArgumentParser) -> list[argparse.ArgumentParser]:
    sub = _subparsers(parser)
    return [parser, *(p for child in (sub.choices.values() if sub else ()) for p in _all_parsers(child))]


def _option_dests(parser: argparse.ArgumentParser) -> set[str]:
    return {
        a.dest
        for a in parser._actions  # pyright: ignore[reportPrivateUsage]
        if not isinstance(a, (argparse._HelpAction, argparse._SubParsersAction))  # pyright: ignore[reportPrivateUsage]
    }


@pytest.fixture
def parser() -> argparse.ArgumentParser:
    return cli_args.build_parser(cli.HANDLERS)


def test_dispatch_keys_are_the_parsers_non_option_keys(parser: argparse.ArgumentParser) -> None:
    every = _all_parsers(parser)
    sub_dests = {sub.dest for p in every if (sub := _subparsers(p)) is not None}
    defaults = {k for p in every for k in p._defaults}  # pyright: ignore[reportPrivateUsage]
    assert sub_dests | defaults == records.DISPATCH_KEYS


def test_every_handler_has_a_minimal_command_line(parser: argparse.ArgumentParser) -> None:
    assert set(_leaf_parsers(parser)) == set(cli.HANDLERS) == set(MINIMAL)


def _expected_fields(parser: argparse.ArgumentParser, key: str) -> set[str]:
    """The record's fields as the parser defines them: the subcommand's options, the global ones, and
    project_id wherever there's a --project (D3)."""
    dests = _option_dests(_leaf_parsers(parser)[key]) | GLOBAL_DESTS
    return dests | ({"project_id"} if "project" in dests else set())


def _prepared(parser: argparse.ArgumentParser, argv: list[str], tmp_path: Path) -> argparse.Namespace:
    ns = parser.parse_args(["--db-path", str(tmp_path / "s.db"), "--projects-dir", str(tmp_path), *argv])
    cli._prepare_args(ns)  # pyright: ignore[reportPrivateUsage]
    return ns


def _mapped_record(handler: object) -> str:
    """The record named on a handler's first line (`a = records.args_as(records.XArgs, args)`)."""
    first = ast.parse(inspect.getsource(handler)).body[0]  # pyright: ignore[reportArgumentType]
    assert isinstance(first, ast.FunctionDef)
    call = first.body[0]
    assert isinstance(call, ast.Assign)
    assert isinstance(call.value, ast.Call)
    record = call.value.args[0]
    assert isinstance(record, ast.Attribute)
    return record.attr


@pytest.mark.parametrize("key", list(MINIMAL))
def test_minimal_command_line_maps_to_its_record(
    key: str, parser: argparse.ArgumentParser, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    argv, record_name = MINIMAL[key]
    ns = _prepared(parser, argv, tmp_path)
    assert ns.func is cli.HANDLERS[key]
    assert _mapped_record(ns.func) == record_name
    record = getattr(records, record_name)
    assert {f.name for f in fields(record)} == _expected_fields(parser, key)
    a = records.args_as(record, ns)
    assert a.db_path == tmp_path / "s.db"
    assert a.projects_dirs == (tmp_path,)
    if "project_id" in _expected_fields(parser, key):
        assert a.project_id is None


@pytest.mark.parametrize("key", PROJECT_COMMANDS)
def test_dot_project_maps_to_project_id(
    key: str, parser: argparse.ArgumentParser, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    argv, record_name = MINIMAL[key]
    a = records.args_as(getattr(records, record_name), _prepared(parser, [*argv, "--project", "."], tmp_path))
    assert a.project is None
    assert a.project_id == resolve_project_identity(str(tmp_path))[0]


@pytest.mark.parametrize("key", PROJECT_COMMANDS)
def test_named_project_keeps_the_substring_filter(
    key: str, parser: argparse.ArgumentParser, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    argv, record_name = MINIMAL[key]
    a = records.args_as(getattr(records, record_name), _prepared(parser, [*argv, "--project", "api"], tmp_path))
    assert a.project == "api"
    assert a.project_id is None


@pytest.mark.parametrize(
    ("flags", "expected"),
    [([], (False, False)), (["--recompress"], (True, False)), (["--repair"], (False, True))],
)
def test_archive_verify_flags_map_to_the_record(
    flags: list[str],
    expected: tuple[bool, bool],
    parser: argparse.ArgumentParser,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    a = records.args_as(records.ArchiveVerifyArgs, _prepared(parser, ["archive", "verify", *flags], tmp_path))
    assert (a.recompress, a.repair) == expected


@pytest.mark.parametrize(
    ("flags", "expected"),
    [([], (False, None)), (["--ack"], (False, ())), (["--all", "--ack", "a", "b"], (True, ("a", "b")))],
)
def test_doctor_format_flags_map_to_the_record(
    flags: list[str],
    expected: tuple[bool, tuple[str, ...] | None],
    parser: argparse.ArgumentParser,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`--ack` absent is None and bare is (), so "ack nothing" and "ack every row" stay apart (D5)."""
    monkeypatch.chdir(tmp_path)
    a = records.args_as(records.DoctorFormatArgs, _prepared(parser, ["doctor", "format", *flags], tmp_path))
    assert (a.show_all, a.ack) == expected


# --- the scan: handlers read the record, never the namespace -------------------------------------------

# The functions that prepare or route the namespace before any handler maps it.
NAMESPACE_OWNERS = {"main", "_prepare_args", "_resolve_dot_project"}


# The modules holding `_cmd_*` handlers: cli.py, and the handlers moved out of it (A2 group 0).
HANDLER_MODULES = ("cli.py", "cli_usage.py", "agents_cli.py", "footprint_cli.py", "hooks_cli.py", "postmortem_cli.py")
HANDLER_PREFIXES = ("_cmd_", "cmd_")  # cli.py's own handlers are private; the moved ones are imported


def _cli_functions(source: str | None = None) -> list[ast.FunctionDef]:
    sources = [source] if source is not None else [Path(cli.__file__).with_name(m).read_text() for m in HANDLER_MODULES]
    return [n for src in sources for n in ast.walk(ast.parse(src)) if isinstance(n, ast.FunctionDef)]


def _is_mapping_line(stmt: ast.stmt) -> bool:
    """`<name> = records.args_as(records.<X>Args, args)`."""
    if not (isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name)):
        return False
    call = stmt.value
    if not (isinstance(call, ast.Call) and len(call.args) == 2 and not call.keywords):
        return False
    func, (record, ns) = call.func, call.args
    return (
        ast.unparse(func) == "records.args_as"
        and isinstance(record, ast.Attribute)
        and ast.unparse(record.value) == "records"
        and record.attr.endswith("Args")
        and isinstance(ns, ast.Name)
        and ns.id == "args"
    )


def _reads_args(nodes: list[ast.stmt]) -> list[int]:
    return [n.lineno for stmt in nodes for n in ast.walk(stmt) if isinstance(n, ast.Name) and n.id == "args"]


def _scan_problems(source: str | None = None) -> list[str]:
    problems: list[str] = []
    for fn in _cli_functions(source):
        if fn.name.startswith(HANDLER_PREFIXES):
            if not fn.body or not _is_mapping_line(fn.body[0]):
                problems.append(f"{fn.name}: first statement isn't `a = records.args_as(records.XArgs, args)`")
            problems.extend(f"{fn.name}: reads args on line {line}" for line in _reads_args(fn.body[1:]))
        elif fn.name not in NAMESPACE_OWNERS:
            params = [p.arg for p in (*fn.args.posonlyargs, *fn.args.args, *fn.args.kwonlyargs)]
            if "args" in params:
                problems.append(f"{fn.name}: takes args")
            all_params = (*fn.args.posonlyargs, *fn.args.args, *fn.args.kwonlyargs)
            problems.extend(
                f"{fn.name}: takes a Namespace as {p.arg}"
                for p in all_params
                if p.arg != "args" and p.annotation is not None and ast.unparse(p.annotation) == "argparse.Namespace"
            )
            problems.extend(f"{fn.name}: reads args on line {line}" for line in _reads_args(fn.body))
    return problems


def test_handlers_map_first_and_read_only_the_record() -> None:
    handlers = [fn.name for fn in _cli_functions() if fn.name.startswith(HANDLER_PREFIXES)]
    assert len(handlers) == len(MINIMAL)
    assert _scan_problems() == []


BAD_SOURCE = """
def _cmd_late(args):
    print(1)
    a = records.args_as(records.LateArgs, args)

def _cmd_wrong_call(args):
    a = records.row_as(records.WrongArgs, args)

def _cmd_reads_again(args):
    a = records.args_as(records.AgainArgs, args)
    print(args.query)

def _helper(args):
    return args.days

def _sneaky(x):
    return getattr(args, "week", False)

def _renamed(ns: argparse.Namespace):
    return ns.days
"""


def test_the_scan_catches_each_kind_of_namespace_read() -> None:
    assert _scan_problems(BAD_SOURCE) == [
        "_cmd_late: first statement isn't `a = records.args_as(records.XArgs, args)`",
        "_cmd_late: reads args on line 4",
        "_cmd_wrong_call: first statement isn't `a = records.args_as(records.XArgs, args)`",
        "_cmd_reads_again: reads args on line 11",
        "_helper: takes args",
        "_helper: reads args on line 14",
        "_sneaky: reads args on line 17",
        "_renamed: takes a Namespace as ns",
    ]


def test_handlers_are_annotated_with_the_namespace() -> None:
    for fn in _cli_functions():
        if fn.name.startswith(HANDLER_PREFIXES):
            (param,) = fn.args.args
            assert param.annotation is not None
            assert ast.unparse(param.annotation) == "argparse.Namespace", fn.name
            assert fn.returns is not None
            assert ast.unparse(fn.returns) == "None", fn.name


def test_global_dests_are_the_top_level_options(parser: argparse.ArgumentParser) -> None:
    assert _option_dests(parser) == GLOBAL_DESTS


# --- field types: argparse's values match the declared types -------------------------------------------

# Command lines that set the options with a type=, nargs or non-None value (minimal lines leave most defaulted).
FULL = {
    "search": ["search", "webhook", "-n", "5", "--context", "--mine", "--include-automated"],
    "context": ["context", "a5b111c6", "pyright", "-n", "3"],
    "analytics": ["analytics", "--month", "--project", "api", "--client", "Acme", "--env", "work"],
    "recent": ["recent", "15", "--env", "work", "--include-automated"],
    "find": ["find", "--days", "30", "--tool", "Bash", "--skill", "tdd", "--file", "cli.py", "-n", "10", "--agents"],
    "tools": ["tools", "Bash", "--agents"],
    "skills": ["skills", "--retired", "--agents"],
    "files": ["files", "cli.py", "-n", "5", "--agents"],
    "agents": ["agents", "a5b111c6"],
    "postmortem": ["postmortem", "a5b111c6"],
    "hooks": ["hooks", "--name", "Stop", "--top", "5", "--days", "30", "--include-automated", "--agents"],
    "footprint": ["footprint", "--by", "tool", "--days", "30", "--top", "5", "--include-automated", "--agents"],
    "activity": ["activity", "--from", "2026-11-18", "--to", "2026-12-18", "--by", "day,project", "--format", "json"],
    "cost": ["cost", "--by", "model", "--days", "30", "--agents"],
    "friction": ["friction", "--by", "skill", "--days", "30", "--agents"],
    "resume": ["resume", "--project", "api"],
    "audit first-tool": ["audit", "first-tool", "--match", "basic-memory", "--before-edit", "--within", "5"],
    "report memory": ["report", "memory", "--days", "7", "--within", "5"],
    "topics": ["topics", "a5b111c6"],
    "stats": ["stats"],
    "index": ["index", "--backfill", "--force", "--session", "a5b111c6"],
    "archive status": ["archive", "status"],
    "archive verify": ["archive", "verify", "--recompress", "--repair"],
    "doctor format": ["doctor", "format", "--all", "--ack", "tool-sandbox", "field:user.x"],
}


def _has_type(value: object, hint: object) -> bool:
    """Whether a runtime value fits a record field's type: bool and int kept apart, unions, tuple[X, ...]."""
    origin, params = typing.get_origin(hint), typing.get_args(hint)
    if origin in (typing.Union, types.UnionType):
        return any(_has_type(value, p) for p in params)
    if origin is tuple:
        return isinstance(value, tuple) and all(
            _has_type(v, params[0]) for v in typing.cast("tuple[object, ...]", value)
        )
    if hint is type(None):
        return value is None
    if hint is int:
        return isinstance(value, int) and not isinstance(value, bool)
    return isinstance(value, typing.cast("type", hint))


def test_full_command_lines_cover_every_handler() -> None:
    assert set(FULL) == set(MINIMAL)


@pytest.mark.parametrize("key", list(MINIMAL))
@pytest.mark.parametrize("which", ["minimal", "full"])
def test_field_values_have_the_declared_types(
    key: str, which: str, parser: argparse.ArgumentParser, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    argv = MINIMAL[key][0] if which == "minimal" else FULL[key]
    record = getattr(records, MINIMAL[key][1])
    a = records.args_as(record, _prepared(parser, argv, tmp_path))
    hints = typing.get_type_hints(record)
    wrong = {
        f.name: (getattr(a, f.name), hints[f.name])
        for f in fields(record)
        if not _has_type(getattr(a, f.name), hints[f.name])
    }
    assert wrong == {}
