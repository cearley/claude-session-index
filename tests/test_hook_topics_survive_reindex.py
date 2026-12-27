"""hook_* session_topics rows are captured live by topic_capture.py and can never be
rebuilt by the indexer. DOMAIN.md invariant 3 / roadmap F0 require that no migration
or re-index ever deletes them, including a forced full re-parse.
"""

from tests.conftest import copy_fixture


def test_hook_periodic_topic_survives_forced_reindex(indexer, project_dir):
    path = copy_fixture("basic-session", project_dir)
    session_id = path.stem

    assert indexer.index_session(file_path=str(path)) is True

    indexer.add_topic(session_id, "Reading config.py", source="hook_periodic", exchange_number=2)
    before = indexer.conn.execute(
        "SELECT topic, source, captured_at FROM session_topics WHERE session_id=?", (session_id,)
    ).fetchall()
    assert len(before) == 1
    assert before[0]["source"] == "hook_periodic"

    # Simulate a forced full re-index of the same unchanged file.
    assert indexer.index_session(file_path=str(path)) is True

    after = indexer.conn.execute(
        "SELECT topic, source, captured_at FROM session_topics WHERE session_id=?", (session_id,)
    ).fetchall()
    assert len(after) == 1
    assert after[0]["source"] == "hook_periodic"
    assert after[0]["topic"] == "Reading config.py"
    assert after[0]["captured_at"] == before[0]["captured_at"]


def test_hook_session_end_topic_survives_backfill_rescan(indexer, project_dir, projects_root):
    path = copy_fixture("compaction-session", project_dir)
    session_id = path.stem

    assert indexer.index_session(file_path=str(path)) is True
    indexer.add_topic(session_id, "Refactored the auth module", source="hook_session_end")

    # backfill_all treats an unchanged file as "skip" (hash-matched) — hook topics
    # must still be untouched afterward.
    stats = indexer.backfill_all()
    assert stats["skipped"] >= 1

    rows = indexer.conn.execute(
        "SELECT topic, source FROM session_topics WHERE session_id=? AND source='hook_session_end'",
        (session_id,),
    ).fetchall()
    assert len(rows) == 1
    assert rows[0]["topic"] == "Refactored the auth module"


def test_forced_reindex_replaces_session_events_but_keeps_hook_topics(indexer, project_dir):
    """AC-N7-2: session_events is a snapshot (delete+reinsert), session_topics'
    hook_* rows are not -- a forced re-index must do both at once."""
    path = copy_fixture("events-session", project_dir)
    session_id = path.stem

    assert indexer.index_session(file_path=str(path)) is True
    indexer.add_topic(session_id, "Fixing the login redirect", source="hook_periodic", exchange_number=1)
    events_before = indexer.conn.execute(
        "SELECT seq, kind, name, detail FROM session_events WHERE session_id=? ORDER BY seq", (session_id,)
    ).fetchall()
    assert events_before
    indexer.conn.execute(
        "INSERT INTO session_events (session_id, seq, kind, name) VALUES (?, 999, 'tool', 'Stale')", (session_id,)
    )
    indexer.conn.commit()

    indexer.backfill_all(force=True)

    events_after = indexer.conn.execute(
        "SELECT seq, kind, name, detail FROM session_events WHERE session_id=? ORDER BY seq", (session_id,)
    ).fetchall()
    assert [tuple(r) for r in events_after] == [tuple(r) for r in events_before]
    topics = indexer.conn.execute(
        "SELECT topic, source FROM session_topics WHERE session_id=? AND source='hook_periodic'", (session_id,)
    ).fetchall()
    assert [tuple(r) for r in topics] == [("Fixing the login redirect", "hook_periodic")]


def test_compaction_summary_topics_are_added_not_duplicated_on_reindex(indexer, project_dir):
    path = copy_fixture("compaction-session", project_dir)
    session_id = path.stem

    indexer.index_session(file_path=str(path))
    indexer.index_session(file_path=str(path))  # re-index the same unchanged content
    indexer.backfill_all(force=True)  # and a forced re-parse

    rows = indexer.conn.execute(
        "SELECT topic FROM session_topics WHERE session_id=? AND source='compaction_summary'",
        (session_id,),
    ).fetchall()
    # The fixture's one isCompactSummary entry yields exactly one topic, however
    # many times the session is re-indexed.
    assert len(rows) == 1
    assert rows[0]["topic"].startswith("This session is being continued from a previous conversation")
