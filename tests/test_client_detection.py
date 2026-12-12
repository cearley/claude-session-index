"""F7: a session that matches a configured client gets that client; one that
doesn't falls back to `default_client` ("Personal" by default) instead of
staying NULL, since "no match" means "your own work," not "unknown" (fixes B7)."""

from session_index.indexer import SessionIndexer
from tests.conftest import fixture_path


def parse(session_id: str, clients=None, default_client="Personal") -> dict:
    idx = SessionIndexer.__new__(SessionIndexer)
    idx.project_name_map = {}
    idx.clients = clients or []
    idx.default_client = default_client
    return idx._parse_session(fixture_path(session_id))


def test_no_clients_configured_leaves_client_none():
    data = parse("basic-session", clients=[])
    assert data["client"] is None


def test_unmatched_session_falls_back_to_default_client():
    data = parse("basic-session", clients=["Willdan"])
    assert data["client"] == "Personal"


def test_matching_project_name_wins_over_default():
    # fixture_path()'s parent dir is literally "fixtures" -- project_name_map is
    # keyed by the raw JSONL parent-dir name, whatever it is.
    idx = SessionIndexer.__new__(SessionIndexer)
    idx.project_name_map = {"fixtures": "Willdan ViewPoint"}
    idx.clients = ["Willdan"]
    idx.default_client = "Personal"
    data = idx._parse_session(fixture_path("basic-session"))
    assert data["client"] == "Willdan"


def test_default_client_is_configurable():
    data = parse("basic-session", clients=["Willdan"], default_client="Internal")
    assert data["client"] == "Internal"
