"""F7: a session that matches a configured client gets that client; one that
doesn't falls back to `default_client` ("Personal" by default) instead of
staying NULL, since "no match" means "your own work," not "unknown" (fixes B7).

Client detection mixes transcript facts with config policy (self.clients,
self.default_client, self.project_name_map), so it stays in
SessionIndexer._parse_session rather than moving to parsing.py -- these
tests exercise the real `indexer` fixture (a fully connected SessionIndexer,
so exclude_projects and everything else is properly initialized too),
overriding just the client-related config attributes under test.
"""

from tests.conftest import fixture_path


def parse(indexer, session_id: str, clients=None, default_client="Personal"):
    indexer.clients = clients or []
    indexer.default_client = default_client
    return indexer._parse_session(fixture_path(session_id))


def test_no_clients_configured_leaves_client_none(indexer):
    data = parse(indexer, "basic-session", clients=[])
    assert data["client"] is None


def test_unmatched_session_falls_back_to_default_client(indexer):
    data = parse(indexer, "basic-session", clients=["Willdan"])
    assert data["client"] == "Personal"


def test_matching_project_name_wins_over_default(indexer):
    # fixture_path()'s parent dir is literally "fixtures" -- project_name_map is
    # keyed by the raw JSONL parent-dir name, whatever it is.
    indexer.project_name_map = {"fixtures": "Willdan ViewPoint"}
    indexer.clients = ["Willdan"]
    indexer.default_client = "Personal"
    data = indexer._parse_session(fixture_path("basic-session"))
    assert data["client"] == "Willdan"


def test_default_client_is_configurable(indexer):
    data = parse(indexer, "basic-session", clients=["Willdan"], default_client="Internal")
    assert data["client"] == "Internal"
