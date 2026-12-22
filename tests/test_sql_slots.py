"""Dynamic queries (A0 step 3): `.sql` templates with named `{slots}`, filled
only from whitelisted fragments (`sql.Template`), and the acceptance rule that
no SQL literal is left in `session_index/*.py` outside the whitelist maps."""

import ast
import re
from collections.abc import Iterator
from pathlib import Path

import pytest

from session_index import analyzer, footprint, hooks_cli, skill_inventory, sql
from session_index.indexer import SessionIndexer
from session_index.search import Filters

PKG = Path(sql.__file__).parent.parent


# --- fill / Template ---------------------------------------------------------


def test_slot_names_in_order():
    assert sql.slot_names("SELECT {a} FROM t WHERE {where} GROUP BY {a}") == ["a", "where"]


def test_slots_in_comment_lines_are_not_slots():
    text = "-- {where} is the filters; {usage} too\nSELECT {col} FROM t\n  -- {order}"
    assert sql.slot_names(text) == ["col"]
    assert sql.fill(text, {"col": "x"}) == "-- {where} is the filters; {usage} too\nSELECT x FROM t\n  -- {order}"


def test_fill_substitutes_every_slot():
    assert sql.fill("SELECT {col} FROM t WHERE {where}", {"col": "x", "where": "1=1"}) == "SELECT x FROM t WHERE 1=1"


def test_fill_with_a_missing_slot_raises():
    with pytest.raises(ValueError, match="missing.*where"):
        sql.fill("SELECT {col} FROM t WHERE {where}", {"col": "x"})


def test_fill_with_an_extra_part_raises():
    with pytest.raises(ValueError, match="extra.*order"):
        sql.fill("SELECT {col} FROM t", {"col": "x", "order": "y"})


def _template(text, **kwargs):
    t = sql.Template(text, **kwargs)
    sql.Template.registry.remove(t)  # keep the demo out of the EXPLAIN coverage check
    return t


def test_template_renders_a_choice_and_the_filters():
    t = _template(
        "SELECT {col} FROM sessions s WHERE {where} ORDER BY {order}",
        choices={"a": {"col": "s.title", "order": "1"}, "b": {"col": "s.client", "order": "2"}},
    )
    f = Filters().like("client", "x")
    assert t.render(f, "b") == "SELECT s.client FROM sessions s WHERE s.client LIKE ? ORDER BY 2"


def test_template_fixed_fragments_fill_their_slots():
    t = _template("SELECT {usage} FROM t WHERE {where}", fixed={"usage": "SUM(x)"})
    assert t.render(Filters()) == "SELECT SUM(x) FROM t WHERE 1=1"


def test_template_rejects_an_unknown_choice():
    t = _template("SELECT {col} FROM t WHERE {where}", choices={"a": {"col": "x"}})
    with pytest.raises(KeyError):
        t.render(Filters(), "x; DROP TABLE t")


def test_template_whose_slots_are_not_all_whitelisted_raises():
    with pytest.raises(ValueError, match="missing.*order"):
        sql.Template("SELECT {col} FROM t WHERE {where} ORDER BY {order}", choices={"a": {"col": "x"}})


def test_template_with_a_whitelisted_slot_the_query_lacks_raises():
    with pytest.raises(ValueError, match="extra.*usage"):
        sql.Template("SELECT 1 FROM t WHERE {where}", fixed={"usage": "SUM(x)"})


# --- EXPLAIN every slot with every fragment ---------------------------------


@pytest.fixture(scope="module")
def fresh_db(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("explain_slots")
    (tmp / "projects").mkdir()
    idx = SessionIndexer(db_path=tmp / "s.db", projects_dirs=[tmp / "projects"])
    idx.connect()
    yield idx.conn
    idx.close()


def _placeholders(text: str) -> int:
    code = re.sub(r"'[^']*'", "", re.sub(r"(?m)^\s*--[^\n]*", "", text))
    return code.count("?")


def _templated_queries():
    return [
        (cls.__name__, name, text)
        for cls in sql.Queries.registry
        for name, text in cls.queries.items()
        if sql.slot_names(text)
    ]


def test_dynamic_queries_exist_for_the_slot_test():
    """search.py and analyzer.py templates are loaded (guards against the slot
    test passing vacuously)."""
    names = {name for _, name, _ in _templated_queries()}
    assert {"find_sessions", "activity", "cost", "cost_per_model", "friction"} <= names
    assert {"time_per_client", "by_project", "tool_trends", "by_mcp_server"} <= names
    assert {"by_group", "by_name", "by_session", "failing_commands", "blocking_commands", "used", "used_in"} <= names


def test_every_templated_query_has_a_whitelist():
    """A query with slots is only usable through a Template, so each one has
    exactly one (and the EXPLAIN below covers all of them)."""
    covered = [t.query for t in sql.Template.registry]
    for _, name, text in _templated_queries():
        assert covered.count(text) == 1, name
    assert None not in (analyzer, footprint, hooks_cli, skill_inventory)  # their Templates register on import


_WHERE_VARIANTS = ["1=1", *Filters.CONDITIONS.values()]


@pytest.mark.parametrize("template", sql.Template.registry, ids=lambda t: t.query.split("\n")[0][:30])
def test_every_slot_compiles_with_every_fragment(fresh_db, template):
    """Every whitelisted choice, and every Filters condition in `{where}`,
    against a fresh schema."""
    checked = 0
    for parts in template.variants():
        wheres = _WHERE_VARIANTS if "where" in sql.slot_names(template.query) else [None]
        for where in wheres:
            filled = dict(parts) if where is None else {**parts, "where": where}
            text = sql.fill(template.query, filled)
            fresh_db.execute(f"EXPLAIN {text}", [None] * _placeholders(text))
            checked += 1
    assert checked


def test_fixed_queries_have_no_slots():
    """The plain EXPLAIN test in test_sql_loader.py skips templated queries;
    make sure the modules' fixed queries really are fixed."""
    for cls in (sql.IndexerSQL, sql.MigrationSQL):
        assert not any(sql.slot_names(t) for t in cls.queries.values()), cls.__name__


# --- acceptance: no SQL literals in session_index/*.py -----------------------

_KEYWORDS = re.compile(r"\b(SELECT|INSERT|UPDATE|DELETE|CREATE|ALTER)\b")

# The whitelist maps: the only places a slot fragment may be written in Python.
_WHITELIST = {
    "search.py": {"_FRICTION_BY", "_SEARCH_CHILDREN", "_SIGNALS"},
    "search_filters.py": {
        "OWNER_FILLS",
        "PROJECT_MATCH",
        "Filters.CONDITIONS",
    },
    "analyzer.py": set(),
    "footprint.py": {"_BY"},
}


def _assigned_names(body: list[ast.stmt], prefix: str = "") -> Iterator[tuple[str, ast.stmt]]:
    """(qualified name, statement) for each assignment in `body` and in its classes' bodies."""
    for node in body:
        if isinstance(node, ast.ClassDef):
            yield from _assigned_names(node.body, f"{prefix}{node.name}.")
        targets = node.targets if isinstance(node, ast.Assign) else [getattr(node, "target", None)]
        for target in targets:
            if isinstance(target, ast.Name):
                yield f"{prefix}{target.id}", node


def _allowed_nodes(tree: ast.Module, names: set[str]) -> set[int]:
    return {id(n) for name, stmt in _assigned_names(tree.body) if name in names for n in ast.walk(stmt)}


def _sql_literals(path: Path, allowed_names: set[str]) -> list[str]:
    tree = ast.parse(path.read_text())
    docstrings = {
        id(n.body[0].value)
        for n in ast.walk(tree)
        if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef))
        and n.body
        and isinstance(n.body[0], ast.Expr)
        and isinstance(n.body[0].value, ast.Constant)
    }
    allowed = _allowed_nodes(tree, allowed_names) | docstrings
    found = []
    for node in ast.walk(tree):
        if id(node) in allowed or not isinstance(node, ast.Constant) or not isinstance(node.value, str):
            continue
        if _KEYWORDS.search(node.value):
            found.append(f"{path.name}:{node.lineno}: {' '.join(node.value.split())[:80]}")
    return found


def test_no_sql_literals_outside_the_whitelist_maps():
    found = []
    for path in sorted(PKG.glob("*.py")):
        found += _sql_literals(path, _WHITELIST.get(path.name, set()))
    assert found == []
