"""Lint ratchet: fail only on findings that lint-baseline.json doesn't record.

Reads each checker's JSON output (ruff, pyright, pylint, complexipy) and normalizes it to keys
without line numbers: (file, rule, message) per checker, counted, and (file, function) -> score for
complexipy functions over the threshold. `check` compares a run against the baseline; `baseline`
rewrites the baseline and refuses to let it grow unless given --allow-growth.

Standard library only; run with the project's Python. See openspec/specs/code-quality-checks/spec.md
for the rules, and openspec/changes/archive/2026-12-18-lint-baseline-ratchet/design.md for the decisions.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

VERSION = 1
LINE_CHECKERS = ("ruff", "pyright", "pylint")
CHECKER_LABELS = {"ruff": "ruff check", "pyright": "pyright", "pylint": "pylint", "complexipy": "complexipy"}


@dataclass(frozen=True, order=True)
class Key:
    file: str
    rule: str
    message: str


@dataclass(frozen=True)
class Finding:
    """One reported finding, with the location it was reported at (for printing only)."""

    key: Key
    line: int
    column: int

    def render(self) -> str:
        return f"{self.key.file}:{self.line}:{self.column} {self.key.rule} {self.key.message}"


@dataclass(frozen=True)
class Function:
    file: str
    name: str
    score: int
    line: int


@dataclass
class Run:
    """Normalized findings of one lint run, for the checkers that were given."""

    findings: dict[str, list[Finding]]
    functions: list[Function] | None  # None when complexipy wasn't run

    def counts(self, checker: str) -> Counter[Key]:
        return Counter(f.key for f in self.findings.get(checker, []))

    def scores(self) -> dict[tuple[str, str], int]:
        return {(f.file, f.name): f.score for f in self.functions or []}


class InputError(Exception):
    """Checker output that can't be read; a crashed checker must never pass."""


# ---- reading checker output -------------------------------------------------------------------


def _relative(path: str, root: Path) -> str:
    p = Path(path)
    if p.is_absolute():
        try:
            return p.resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            return p.as_posix()
    return p.as_posix()


def _message(text: str) -> str:
    """One-line message: pyright's multi-line details are joined, non-breaking spaces collapsed."""
    return " ".join(text.replace("\u00a0", " ").split())


def _ruff(data: object, root: Path) -> list[Finding]:
    return [
        Finding(
            Key(_relative(d["filename"], root), d["code"] or "", _message(d["message"])),
            d["location"]["row"],
            d["location"]["column"],
        )
        for d in _as_list(data)
    ]


def _pyright(data: object, root: Path) -> list[Finding]:
    if not isinstance(data, dict) or "generalDiagnostics" not in data:
        raise InputError("no generalDiagnostics")
    if data.get("summary", {}).get("filesAnalyzed", 1) == 0:
        raise InputError("pyright analyzed no files")
    found: list[Finding] = []
    for d in data["generalDiagnostics"]:
        start = d.get("range", {}).get("start", {})
        rule = d.get("rule") or d.get("severity", "")
        found.append(
            Finding(
                Key(_relative(d["file"], root), rule, _message(d["message"])),
                start.get("line", 0) + 1,
                start.get("character", 0) + 1,
            )
        )
    return found


def _pylint(data: object, root: Path) -> list[Finding]:
    return [
        Finding(
            Key(_relative(d["path"], root), f"{d['message-id']} {d['symbol']}", _message(d["message"])),
            d["line"],
            d["column"] + 1,
        )
        for d in _as_list(data)
    ]


def _complexipy(data: object, root: Path) -> list[Function]:
    return [
        Function(_relative(d["path"], root), d["function_name"], int(d["complexity"]), d.get("line_start", 0))
        for d in _as_list(data)
    ]


def _as_list(data: object) -> list[dict]:
    if not isinstance(data, list):
        raise InputError("expected a JSON list")
    return data


READERS: dict[str, Callable[[object, Path], list[Finding]]] = {"ruff": _ruff, "pyright": _pyright, "pylint": _pylint}


def _read_json(checker: str, path: Path) -> object:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise InputError(f"{checker}: can't read its JSON output {path} ({exc})") from exc
    if data is None:
        raise InputError(f"{checker}: empty JSON output in {path}")
    return data


def read_run(paths: dict[str, Path | None], root: Path, threshold: int) -> Run:
    findings: dict[str, list[Finding]] = {}
    for checker in LINE_CHECKERS:
        path = paths.get(checker)
        if path is None:
            continue
        try:
            findings[checker] = READERS[checker](_read_json(checker, path), root)
        except (KeyError, TypeError) as exc:
            raise InputError(f"{checker}: unexpected JSON output in {path} ({exc})") from exc
    functions = None
    if (path := paths.get("complexipy")) is not None:
        try:
            functions = [f for f in _complexipy(_read_json("complexipy", path), root) if f.score > threshold]
        except (KeyError, TypeError, ValueError) as exc:
            raise InputError(f"complexipy: unexpected JSON output in {path} ({exc})") from exc
    return Run(findings, functions)


def complexity_threshold(root: Path) -> int:
    """complexipy's max-complexity-allowed from pyproject.toml (stdlib tomllib on 3.11+, else a regex)."""
    text = (root / "pyproject.toml").read_text(encoding="utf-8")
    missing = InputError("pyproject.toml has no [tool.complexipy] max-complexity-allowed")
    try:
        import tomllib  # noqa: PLC0415  (3.11+)
    except ImportError:
        section = re.search(r"^\[tool\.complexipy\]\s*$(.*?)(?=^\[|\Z)", text, re.M | re.S)
        match = section and re.search(r"^max-complexity-allowed\s*=\s*(\d+)", section.group(1), re.M)
        if not match:
            raise missing from None
        return int(match.group(1))
    try:
        return int(tomllib.loads(text)["tool"]["complexipy"]["max-complexity-allowed"])
    except (KeyError, TypeError, ValueError) as exc:
        raise missing from exc


# ---- the baseline -----------------------------------------------------------------------------


@dataclass
class Baseline:
    counts: dict[str, Counter[Key]]
    scores: dict[tuple[str, str], int]

    @classmethod
    def empty(cls) -> Baseline:
        return cls({c: Counter() for c in LINE_CHECKERS}, {})

    @classmethod
    def load(cls, path: Path) -> Baseline:
        if not path.exists():
            return cls.empty()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("version") != VERSION:
                raise InputError(f"baseline {path} has version {data.get('version')!r}, expected {VERSION}")
            counts = {c: Counter() for c in LINE_CHECKERS}
            for checker, entries in data["findings"].items():
                counts[checker] = Counter({Key(e["file"], e["rule"], e["message"]): e["count"] for e in entries})
            scores = {(e["file"], e["function"]): e["score"] for e in data["complexipy"]}
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise InputError(f"baseline {path} is malformed ({exc}); delete it and run `just lint-baseline --allow-growth`") from exc
        return cls(counts, scores)

    @classmethod
    def from_run(cls, run: Run) -> Baseline:
        return cls({c: run.counts(c) for c in LINE_CHECKERS}, run.scores())

    def to_json(self) -> str:
        findings = {
            checker: [
                {"file": k.file, "rule": k.rule, "message": k.message, "count": n}
                for k, n in sorted(self.counts[checker].items())
            ]
            for checker in LINE_CHECKERS
        }
        functions = [{"file": f, "function": name, "score": s} for (f, name), s in sorted(self.scores.items())]
        data = {"version": VERSION, "findings": findings, "complexipy": functions}
        return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def new_findings(run: Run, base: Baseline) -> dict[str, list[Finding]]:
    """Per checker, the findings beyond each key's recorded count (the later-reported instances)."""
    result: dict[str, list[Finding]] = {}
    for checker, found in run.findings.items():
        allowed = Counter(base.counts.get(checker, Counter()))
        extra: list[Finding] = []
        for finding in found:
            if allowed[finding.key] > 0:
                allowed[finding.key] -= 1
            else:
                extra.append(finding)
        result[checker] = extra
    return result


def risen_functions(functions: list[Function], base: Baseline) -> list[tuple[Function, int | None]]:
    """complexipy functions over the threshold that are new or score higher than recorded."""
    risen: list[tuple[Function, int | None]] = []
    for f in functions:
        recorded = base.scores.get((f.file, f.name))
        if recorded is None or f.score > recorded:
            risen.append((f, recorded))
    return risen


def growth(old: Baseline, new: Baseline) -> list[str]:
    """What `new` adds over `old`: new keys, raised counts, raised or new scores."""
    grown: list[str] = []
    for checker in LINE_CHECKERS:
        for key, n in sorted(new.counts[checker].items()):
            was = old.counts[checker][key]
            if n > was:
                grown.append(f"{checker}: {key.file} {key.rule} {key.message} ({was} -> {n})")
    for (file, name), score in sorted(new.scores.items()):
        was = old.scores.get((file, name))
        if was is None or score > was:
            grown.append(f"complexipy: {file} {name} ({was if was is not None else 'not recorded'} -> {score})")
    return grown


# ---- commands ---------------------------------------------------------------------------------


def _print_findings(lines: Iterable[str]) -> None:
    for line in lines:
        print(f"      {line}")


def _check_lines(checker: str, found: list[Finding], extra: list[Finding], show_all: bool) -> bool:
    label = CHECKER_LABELS[checker]
    if extra:
        print(f"FAIL  {label}: {len(extra)} new, {len(found) - len(extra)} recorded")
        _print_findings(f"NEW {f.render()}" for f in extra)
    else:
        print(f"ok    {label}: {len(found)} recorded" if found else f"ok    {label}")
    if show_all:
        extra_ids = {id(f) for f in extra}
        _print_findings(f.render() for f in found if id(f) not in extra_ids)
    return not extra


def _check_complexity(functions: list[Function], base: Baseline, show_all: bool) -> bool:
    risen = risen_functions(functions, base)
    if risen:
        print(f"FAIL  complexipy: {len(risen)} function(s) over the threshold or more complex than recorded")
        _print_findings(
            f"NEW {f.file}:{f.line} {f.name} {f.score}" + ("" if was is None else f" (recorded {was})")
            for f, was in risen
        )
    else:
        print(f"ok    complexipy: {len(functions)} recorded" if functions else "ok    complexipy")
    if show_all:
        risen_ids = {id(f) for f, _ in risen}
        _print_findings(f"{f.file}:{f.line} {f.name} {f.score}" for f in functions if id(f) not in risen_ids)
    return not risen


def check(run: Run, base: Baseline, show_all: bool) -> int:
    new = new_findings(run, base)
    passed = [_check_lines(c, run.findings[c], new[c], show_all) for c in LINE_CHECKERS if c in run.findings]
    if run.functions is not None:
        passed.append(_check_complexity(run.functions, base, show_all))
    return 0 if all(passed) else 1


def rewrite(run: Run, old: Baseline, path: Path, allow_growth: bool) -> int:
    new = Baseline.from_run(run)
    grown = growth(old, new)
    if grown and not allow_growth:
        print(
            f"The baseline would grow by {len(grown)} finding(s); not written. Fix them, or pass "
            "--allow-growth to record them (the growth shows in the diff of the baseline file):",
            file=sys.stderr,
        )
        for line in grown[:40]:
            print(f"  {line}", file=sys.stderr)
        return 1
    path.write_text(new.to_json(), encoding="utf-8")
    total = sum(sum(c.values()) for c in new.counts.values())
    print(
        f"Wrote {path.name}: {total} finding(s), {len(new.scores)} complex function(s)"
        + (f"; {len(grown)} added" if grown else "")
    )
    return 0


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Fail only on lint findings that lint-baseline.json doesn't record.")
    parser.add_argument("command", choices=("check", "baseline"))
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="repo root (paths are stored relative to it)")
    parser.add_argument("--baseline", type=Path, help="baseline file, default <root>/lint-baseline.json")
    parser.add_argument("--all", action="store_true", help="check: also print the recorded findings")
    parser.add_argument("--allow-growth", action="store_true", help="baseline: allow new or raised entries")
    for checker in (*LINE_CHECKERS, "complexipy"):
        parser.add_argument(f"--{checker}", type=Path, help=f"{checker}'s JSON output")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    root: Path = args.root
    path: Path = args.baseline or root / "lint-baseline.json"
    paths = {c: getattr(args, c) for c in (*LINE_CHECKERS, "complexipy")}
    if args.command == "baseline" and any(p is None for p in paths.values()):
        print("lint ratchet: `baseline` needs every checker's output", file=sys.stderr)
        return 2
    try:
        run = read_run(paths, root, complexity_threshold(root))
        base = Baseline.load(path)
    except (InputError, OSError) as exc:
        print(f"lint ratchet: {exc}", file=sys.stderr)
        return 2
    if args.command == "baseline":
        return rewrite(run, base, path, args.allow_growth)
    return check(run, base, args.all)


if __name__ == "__main__":
    sys.exit(main())
