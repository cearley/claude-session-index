"""The index's overview for `sessions stats` (moved out of `SessionIndexer.get_stats` in A2 group 0)."""

import sqlite3

try:
    from .records import DateRange, DbStats
    from .sql import IndexerSQL
except ImportError:
    from records import DateRange, DbStats
    from sql import IndexerSQL


def db_stats(conn: sqlite3.Connection) -> DbStats:
    """Session, topic, tool and agent counts, the per-project and per-client session counts, the top tools, and the
    date range of the indexed sessions."""

    def count(query: str) -> int:
        return conn.execute(query).fetchone()[0]

    row = conn.execute(IndexerSQL.date_range).fetchone()
    return DbStats(
        total_sessions=count(IndexerSQL.count_sessions),
        total_topics=count(IndexerSQL.count_topics),
        total_tools=count(IndexerSQL.count_tools),
        total_agents=count(IndexerSQL.count_agents),
        by_project={r[0]: r[1] for r in conn.execute(IndexerSQL.sessions_by_project)},
        by_client={r[0]: r[1] for r in conn.execute(IndexerSQL.sessions_by_client)},
        top_tools={r[0]: r[1] for r in conn.execute(IndexerSQL.top_tools)},
        sessions_with_topics=count(IndexerSQL.sessions_with_topics),
        date_range=DateRange(
            earliest=row["earliest"][:10] if row["earliest"] else None,
            latest=row["latest"][:10] if row["latest"] else None,
        ),
    )
