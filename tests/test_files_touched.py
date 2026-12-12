"""N2: files touched are recorded per session (fixes G2, serves UC2). New
snapshot table session_files(session_id, path, rel_path, op, count, first_ts,
last_ts), one row per (session_id, path, op). Paths come from Read/Edit/Write/
MultiEdit/NotebookEdit tool_use inputs; Grep/Glob path arguments are deliberately
excluded (a search root isn't a file "touched")."""

from session_index.search import SessionSearch
from tests.conftest import copy_fixture


def test_file_usage_is_extracted_per_op_with_counts_and_timestamps(indexer, project_dir):
    path = copy_fixture("files-touched-session", project_dir)
    data = indexer._parse_session(path)

    by_op = {(f["path"], f["op"]): f for f in data["files"]}

    skill_read = by_op[("/Users/testuser/work/demo-project/skills/setup-memory-workflow/SKILL.md", "Read")]
    assert skill_read["count"] == 1
    assert skill_read["first_ts"] == "2026-03-01T09:00:05.000Z"

    skill_edit = by_op[("/Users/testuser/work/demo-project/skills/setup-memory-workflow/SKILL.md", "Edit")]
    assert skill_edit["count"] == 2
    assert skill_edit["first_ts"] == "2026-03-01T09:00:10.000Z"
    assert skill_edit["last_ts"] == "2026-03-01T09:00:15.000Z"

    write = by_op[("/Users/testuser/work/demo-project/README.md", "Write")]
    assert write["count"] == 1

    notebook = by_op[("/Users/testuser/work/demo-project/analysis.ipynb", "NotebookEdit")]
    assert notebook["count"] == 1


def test_grep_and_glob_path_arguments_are_not_recorded_as_files_touched(indexer, project_dir):
    path = copy_fixture("files-touched-session", project_dir)
    data = indexer._parse_session(path)

    paths = {f["path"] for f in data["files"]}
    assert "/Users/testuser/work/demo-project" not in paths


def test_rel_path_is_relative_to_the_session_cwd(indexer, project_dir):
    path = copy_fixture("files-touched-session", project_dir)
    data = indexer._parse_session(path)

    by_path = {f["path"]: f for f in data["files"]}
    skill_file = by_path["/Users/testuser/work/demo-project/skills/setup-memory-workflow/SKILL.md"]
    assert skill_file["rel_path"] == "skills/setup-memory-workflow/SKILL.md"


def test_session_files_table_has_one_row_per_path_and_op(indexer, project_dir):
    path = copy_fixture("files-touched-session", project_dir)
    indexer.index_session(file_path=str(path))

    rows = indexer.conn.execute(
        "SELECT path, op, count FROM session_files WHERE session_id=? ORDER BY path, op",
        ("files-touched-session",),
    ).fetchall()
    ops = {(r["path"], r["op"]): r["count"] for r in rows}
    assert ops[("/Users/testuser/work/demo-project/skills/setup-memory-workflow/SKILL.md", "Edit")] == 2
    assert ("/Users/testuser/work/demo-project", "Grep") not in ops


def test_reindexing_replaces_session_files_rows_not_duplicates(indexer, project_dir):
    path = copy_fixture("files-touched-session", project_dir)
    indexer.index_session(file_path=str(path))
    indexer.index_session(file_path=str(path))

    rows = indexer.conn.execute(
        "SELECT COUNT(*) as n FROM session_files WHERE session_id=?",
        ("files-touched-session",),
    ).fetchone()
    # SKILL.md/Read, SKILL.md/Edit, README.md/Write, analysis.ipynb/NotebookEdit
    assert rows["n"] == 4


def test_files_cli_finds_a_session_by_path_substring(indexer, project_dir):
    path = copy_fixture("files-touched-session", project_dir)
    indexer.index_session(file_path=str(path))

    searcher = SessionSearch(db_path=indexer.db_path)
    searcher.conn = indexer.conn
    results = searcher.files_usage(path_substring="setup-memory-workflow")

    assert len(results) >= 1
    assert all(r["session_id"] == "files-touched-session" for r in results)
    ops = {r["op"] for r in results}
    assert ops == {"Read", "Edit"}


def test_files_cli_for_one_session_lists_everything_touched(indexer, project_dir):
    path = copy_fixture("files-touched-session", project_dir)
    indexer.index_session(file_path=str(path))

    searcher = SessionSearch(db_path=indexer.db_path)
    searcher.conn = indexer.conn
    results = searcher.files_usage(session_id="files-touched-session")

    touched_paths = {r["path"] for r in results}
    assert touched_paths == {
        "/Users/testuser/work/demo-project/skills/setup-memory-workflow/SKILL.md",
        "/Users/testuser/work/demo-project/README.md",
        "/Users/testuser/work/demo-project/analysis.ipynb",
    }


def test_find_dash_dash_file_filters_sessions_by_touched_path(indexer, project_dir):
    path = copy_fixture("files-touched-session", project_dir)
    indexer.index_session(file_path=str(path))

    searcher = SessionSearch(db_path=indexer.db_path)
    searcher.conn = indexer.conn
    results = searcher.find(file="setup-memory-workflow")

    assert len(results) == 1
    assert results[0]["session_id"] == "files-touched-session"
