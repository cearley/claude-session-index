"""The lint ratchet (scripts/lint_ratchet.py): only findings missing from lint-baseline.json fail.

Checker output comes from captured JSON in tests/fixtures/lint/ (ruff 0.17.6, pyright 1.1.414,
pylint 4.1.4, complexipy 9.0.0, run on session_index/), so no checker runs here. Those captures
use /repo for the checkout path; each test swaps in its own tmp root.
"""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).parent / "fixtures" / "lint"
CHECKERS = ("ruff", "pyright", "pylint", "complexipy")

_spec = importlib.util.spec_from_file_location("lint_ratchet", REPO / "scripts" / "lint_ratchet.py")
assert _spec and _spec.loader
lint_ratchet = importlib.util.module_from_spec(_spec)
sys.modules["lint_ratchet"] = lint_ratchet  # dataclasses look their module up
_spec.loader.exec_module(lint_ratchet)


@pytest.fixture
def root(tmp_path):
    """A fake checkout: a pyproject.toml with complexipy's threshold, plus one dir of checker output."""
    (tmp_path / "pyproject.toml").write_text("[tool.complexipy]\nmax-complexity-allowed = 15\n")
    (tmp_path / "out").mkdir()
    return tmp_path


def load(name):
    return json.loads((FIXTURES / f"{name}.json").read_text())


def write_outputs(root, **data):
    """Write each checker's output (the captured fixture unless overridden) and return the CLI args."""
    args = []
    for name in CHECKERS:
        value = data.get(name, load(name))
        path = root / "out" / f"{name}.json"
        path.write_text(json.dumps(value).replace("/repo", str(root)))
        args += [f"--{name}", str(path)]
    return args


def run(root, command, *extra, **data):
    argv = [command, "--root", str(root), "--baseline", str(root / "lint-baseline.json")]
    return lint_ratchet.main(argv + list(extra) + write_outputs(root, **data))


def baseline(root):
    assert run(root, "baseline", "--allow-growth") == 0


def pyright_with(*diagnostics):
    data = load("pyright")
    data["generalDiagnostics"] = list(diagnostics)
    return data


def test_recorded_finding_passes(root, capsys):
    baseline(root)
    capsys.readouterr()
    assert run(root, "check") == 0
    out = capsys.readouterr().out
    assert "NEW" not in out


def test_moved_finding_passes(root):
    baseline(root)
    ruff = load("ruff")
    for finding in ruff:
        finding["location"]["row"] += 40
        finding["end_location"]["row"] += 40
    pylint = load("pylint")
    pylint[0]["line"] = 7
    assert run(root, "check", ruff=ruff, pylint=pylint) == 0


def test_extra_instance_fails(root, capsys):
    baseline(root)
    capsys.readouterr()
    first = load("pyright")["generalDiagnostics"][0]
    again = json.loads(json.dumps(first))
    again["range"]["start"]["line"] = 998  # pyright lines are 0-based
    data = pyright_with(*load("pyright")["generalDiagnostics"], again)
    assert run(root, "check", pyright=data) == 1
    out = capsys.readouterr().out
    assert "session_index/analyzer.py:999" in out
    assert first["rule"] in out


def test_new_finding_in_another_file_fails(root):
    baseline(root)
    ruff = load("ruff")
    moved = json.loads(json.dumps(ruff[0]))
    moved["filename"] = "/repo/session_index/cli.py"
    assert run(root, "check", ruff=[*ruff, moved]) == 1


def test_new_complex_function_fails(root, capsys):
    baseline(root)
    capsys.readouterr()
    cx = load("complexipy")
    cx.append({**cx[0], "function_name": "brand_new", "complexity": 16})
    assert run(root, "check", complexipy=cx) == 1
    assert "brand_new" in capsys.readouterr().out


def test_function_at_threshold_passes(root):
    baseline(root)
    cx = load("complexipy")
    cx.append({**cx[0], "function_name": "brand_new", "complexity": 15})
    assert run(root, "check", complexipy=cx) == 0


def test_higher_score_fails(root, capsys):
    baseline(root)
    capsys.readouterr()
    cx = load("complexipy")
    target = next(f for f in cx if f["function_name"] == "format_context")
    target["complexity"] += 1
    assert run(root, "check", complexipy=cx) == 1
    assert "format_context" in capsys.readouterr().out


def test_lower_score_passes(root):
    baseline(root)
    cx = load("complexipy")
    target = next(f for f in cx if f["function_name"] == "format_context")
    target["complexity"] -= 5
    assert run(root, "check", complexipy=cx) == 0


def test_baseline_is_line_free_and_relative(root):
    baseline(root)
    text = (root / "lint-baseline.json").read_text()
    assert str(root) not in text
    data = json.loads(text)
    ruff = data["findings"]["ruff"]
    assert {
        "file": "session_index/analyzer.py",
        "rule": "PLR0912",
        "message": "Too many branches (9 > 8)",
        "count": 1,
    } in ruff
    assert {"file": "session_index/analyzer.py", "function": "format_context", "score": 25} in data["complexipy"]
    assert all(f["function"] != "_rows" for f in data["complexipy"])  # under the threshold
    entries = [*data["complexipy"], *(e for checker in data["findings"].values() for e in checker)]
    assert all(set(e) <= {"file", "rule", "message", "count", "function", "score"} for e in entries)


def test_rewrite_drops_fixed_findings(root):
    baseline(root)
    assert run(root, "baseline", ruff=load("ruff")[1:]) == 0
    ruff = json.loads((root / "lint-baseline.json").read_text())["findings"]["ruff"]
    assert all(f["message"] != "Too many branches (9 > 8)" for f in ruff)
    assert len(ruff) == 2


def test_rewrite_refuses_growth(root, capsys):
    baseline(root)
    before = (root / "lint-baseline.json").read_text()
    capsys.readouterr()
    cx = load("complexipy")
    target = next(f for f in cx if f["function_name"] == "format_context")
    target["complexity"] += 1
    assert run(root, "baseline", complexipy=cx) == 1
    assert (root / "lint-baseline.json").read_text() == before
    assert "--allow-growth" in capsys.readouterr().err


def test_rewrite_allows_growth_when_asked(root):
    baseline(root)
    ruff = load("ruff")
    assert run(root, "baseline", "--allow-growth", ruff=[*ruff, ruff[0]]) == 0
    recorded = json.loads((root / "lint-baseline.json").read_text())["findings"]["ruff"]
    assert {
        "file": "session_index/analyzer.py",
        "rule": "PLR0912",
        "message": "Too many branches (9 > 8)",
        "count": 2,
    } in recorded


def test_first_baseline_needs_allow_growth(root):
    assert run(root, "baseline") == 1
    assert not (root / "lint-baseline.json").exists()


def test_all_prints_recorded_findings(root, capsys):
    baseline(root)
    capsys.readouterr()
    assert run(root, "check", "--all") == 0
    out = capsys.readouterr().out
    assert "session_index/analyzer.py:60:5" in out  # a recorded ruff finding, with its line
    assert "format_context" in out


def test_unreadable_checker_output_fails(root, capsys):
    baseline(root)
    args = ["check", "--root", str(root), "--baseline", str(root / "lint-baseline.json")]
    bad = root / "out" / "bad.json"
    bad.write_text("pyright crashed\n")
    assert lint_ratchet.main([*args, "--pyright", str(bad)]) == 2
    assert "pyright" in capsys.readouterr().err


def test_only_given_checkers_are_compared(root):
    """`just lint <files>` runs on a subset: baseline entries for other files and checkers don't matter."""
    baseline(root)
    args = ["check", "--root", str(root), "--baseline", str(root / "lint-baseline.json")]
    path = root / "out" / "ruff-subset.json"
    path.write_text(json.dumps(load("ruff")[:1]).replace("/repo", str(root)))
    assert lint_ratchet.main([*args, "--ruff", str(path)]) == 0


def test_rewrite_refuses_raised_count(root):
    baseline(root)
    ruff = load("ruff")
    assert run(root, "baseline", ruff=[*ruff, ruff[0]]) == 1


def test_absolute_pylint_and_complexipy_paths_match(root):
    baseline(root)
    pylint = load("pylint")
    pylint[0]["path"] = "/repo/" + pylint[0]["path"]
    cx = load("complexipy")
    for f in cx:
        f["path"] = "/repo/" + f["path"]
    assert run(root, "check", pylint=pylint, complexipy=cx) == 0


def test_pyright_that_analyzed_nothing_fails(root, capsys):
    baseline(root)
    empty = load("pyright")
    empty["generalDiagnostics"] = []
    empty["summary"]["filesAnalyzed"] = 0
    assert run(root, "check", pyright=empty) == 2
    assert "pyright" in capsys.readouterr().err


def test_malformed_baseline_fails_cleanly(root, capsys):
    (root / "lint-baseline.json").write_text('{"version": 99}\n')
    assert run(root, "check") == 2
    assert "baseline" in capsys.readouterr().err


def test_missing_threshold_fails_cleanly(root, capsys):
    (root / "pyproject.toml").write_text("[tool.other]\n")
    assert run(root, "check") == 2
    assert "max-complexity-allowed" in capsys.readouterr().err
