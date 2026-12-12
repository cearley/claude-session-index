"""F6: model is the most-used non-synthetic model, session_models breaks usage
down per model (deduping streamed duplicates by message.id), and exchange_count
means real user turns rather than every raw JSONL entry (fixes B7, B10)."""

from session_index.indexer import SessionIndexer
from tests.conftest import copy_fixture, fixture_path


def parse(session_id: str) -> dict:
    idx = SessionIndexer.__new__(SessionIndexer)
    idx.project_name_map = {}
    idx.clients = []
    return idx._parse_session(fixture_path(session_id))


def test_model_skips_synthetic_in_favor_of_the_real_model():
    data = parse("synthetic-model-session")
    assert data["model"] == "claude-sonnet-5-20261001"


def test_session_models_breakdown_has_one_row_per_real_model():
    data = parse("synthetic-model-session")
    models = {m["model"]: m for m in data["models"]}
    assert "claude-sonnet-5-20261001" in models
    assert models["claude-sonnet-5-20261001"]["messages"] == 2
    assert models["claude-sonnet-5-20261001"]["output_tokens"] == 12


def test_session_models_dedupes_streamed_duplicates_by_message_id():
    data = parse("streamed-duplicate-session")
    models = {m["model"]: m for m in data["models"]}
    row = models["claude-sonnet-5-20261001"]
    # 3 streamed chunks of msg_dup001 (same usage each) + 1 msg_dup002 --
    # deduped by message.id, this is 2 messages, not 4.
    assert row["messages"] == 2
    assert row["input_tokens"] == 13
    assert row["output_tokens"] == 54
    assert row["cache_creation_input_tokens"] == 100
    assert row["cache_read_input_tokens"] == 0


def test_exchange_count_means_real_user_turns_not_raw_entries():
    data = parse("noise-session")
    # 6 raw user entries, but only 2 are real text and 1 is a slash command --
    # caveat-only, skill-body and interrupt entries don't count as a "turn".
    assert data["exchange_count"] == 3


def test_message_count_keeps_the_old_raw_entry_count():
    data = parse("noise-session")
    assert data["message_count"] == 11


def test_streamed_duplicate_session_exchange_vs_message_count():
    data = parse("streamed-duplicate-session")
    assert data["exchange_count"] == 2  # 2 real user turns
    assert data["message_count"] == 6  # 2 user + 4 raw assistant entries


def test_indexing_writes_session_models_and_message_count(indexer, project_dir):
    path = copy_fixture("synthetic-model-session", project_dir)
    indexer.index_session(file_path=str(path))

    session = indexer.conn.execute(
        "SELECT model, exchange_count, message_count FROM sessions WHERE session_id=?",
        ("synthetic-model-session",),
    ).fetchone()
    assert session["model"] == "claude-sonnet-5-20261001"
    assert session["message_count"] == 5

    rows = indexer.conn.execute(
        "SELECT * FROM session_models WHERE session_id=? ORDER BY model",
        ("synthetic-model-session",),
    ).fetchall()
    models = {r["model"]: r for r in rows}
    assert "<synthetic>" in models
    assert models["<synthetic>"]["messages"] == 1
    assert models["claude-sonnet-5-20261001"]["messages"] == 2


def test_reindexing_replaces_session_models_rows(indexer, project_dir):
    path = copy_fixture("synthetic-model-session", project_dir)
    indexer.index_session(file_path=str(path))
    indexer.index_session(file_path=str(path))

    rows = indexer.conn.execute(
        "SELECT * FROM session_models WHERE session_id=?", ("synthetic-model-session",)
    ).fetchall()
    assert len(rows) == 2  # not duplicated by the second index pass
