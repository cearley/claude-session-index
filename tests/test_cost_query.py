"""N4: SessionSearch.cost() sums session_models token usage per
project/model/env/day, computes cache-hit-rate, excludes automated sessions
by default, and adds an estimated-cost column only when a price table is
given. `sessions cost` is the CLI on top of it."""

import json
import sys

import pytest

from session_index import cli
from session_index import config as config_module
from session_index.search import SessionSearch
from tests.conftest import copy_fixture

MODEL = "claude-sonnet-5-20261001"


def _write_cache_session(project_dir, session_id="cache-session"):
    """A two-turn session (not automated: exchange_count 2) whose usage has
    cache reads, including a streamed duplicate of one message.id that must
    not be double-counted."""
    base = {
        "cwd": "/Users/testuser/work/demo-project",
        "sessionId": session_id,
        "version": "2.1.100",
        "gitBranch": "main",
        "entrypoint": "cli",
    }

    def user(ts, text):
        return {
            **base,
            "type": "user",
            "timestamp": ts,
            "uuid": f"u-{ts}",
            "message": {"role": "user", "content": text},
        }

    def asst(ts, msg_id, usage):
        return {
            **base,
            "type": "assistant",
            "timestamp": ts,
            "uuid": f"a-{ts}",
            "message": {
                "id": msg_id,
                "role": "assistant",
                "model": MODEL,
                "content": [{"type": "text", "text": "ok"}],
                "usage": usage,
            },
        }

    u1 = {"input_tokens": 10, "output_tokens": 20, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 30}
    u2 = {"input_tokens": 10, "output_tokens": 20, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 50}
    entries = [
        user("2026-04-02T10:00:00.000Z", "First question."),
        asst("2026-04-02T10:00:01.000Z", "msg_c1", u1),
        asst("2026-04-02T10:00:02.000Z", "msg_c1", u1),  # streamed duplicate
        user("2026-04-02T10:01:00.000Z", "Second question."),
        asst("2026-04-02T10:01:01.000Z", "msg_c2", u2),
    ]
    path = project_dir / f"{session_id}.jsonl"
    path.write_text("\n".join(json.dumps(e) for e in entries) + "\n")
    return path


def _searcher(indexer):
    s = SessionSearch(db_path=indexer.db_path)
    s.conn = indexer.conn
    return s


def test_cost_by_model_sums_tokens_and_cache_hit_rate(indexer, project_dir):
    indexer.index_session(file_path=str(_write_cache_session(project_dir)))

    rows = _searcher(indexer).cost(by="model")

    assert len(rows) == 1
    r = rows[0]
    assert r.row.label == MODEL
    # msg_c1 counted once despite its streamed duplicate, plus msg_c2.
    assert r.row.input_tokens == 20
    assert r.row.output_tokens == 40
    assert r.row.cache_read_input_tokens == 80
    assert r.row.cache_creation_input_tokens == 0
    assert r.row.session_count == 1
    assert r.cache_hit_rate == pytest.approx(80 / (80 + 20))
    assert r.estimated_cost is None


def test_cost_excludes_automated_sessions_by_default(indexer, project_dir):
    indexer.index_session(file_path=str(copy_fixture("tmp-cwd-session", project_dir)))
    indexer.index_session(file_path=str(copy_fixture("streamed-duplicate-session", project_dir)))

    default_rows = _searcher(indexer).cost(by="model")
    all_rows = _searcher(indexer).cost(by="model", include_automated=True)

    assert default_rows[0].row.session_count == 1
    assert all_rows[0].row.session_count == 2


def test_cost_rollup_matches_deduped_session_models_totals(indexer, project_dir):
    """AC-N4-3: the streamed-duplicate fixture repeats msg_dup001's usage on
    three JSONL entries; the cost rollup must equal the deduped
    session_models row (13 input / 54 output / 100 cache-write), not the
    raw per-entry sum."""
    indexer.index_session(file_path=str(copy_fixture("streamed-duplicate-session", project_dir)))

    table = indexer.conn.execute(
        """SELECT SUM(input_tokens) i, SUM(output_tokens) o,
                  SUM(cache_creation_input_tokens) cw, SUM(cache_read_input_tokens) cr
           FROM session_models WHERE session_id = 'streamed-duplicate-session'"""
    ).fetchone()
    rows = _searcher(indexer).cost(by="project")

    assert len(rows) == 1
    r = rows[0]
    assert (r.row.input_tokens, r.row.output_tokens) == (13, 54)
    assert r.row.cache_creation_input_tokens == 100
    assert (
        r.row.input_tokens,
        r.row.output_tokens,
        r.row.cache_creation_input_tokens,
        r.row.cache_read_input_tokens,
    ) == tuple(table)


def test_cost_cache_hit_rate_is_none_without_input_or_cache_reads(indexer, project_dir):
    indexer.index_session(file_path=str(copy_fixture("synthetic-model-session", project_dir)))

    rows = {r.row.label: r for r in _searcher(indexer).cost(by="model")}

    assert rows["<synthetic>"].cache_hit_rate is None
    assert rows[MODEL].cache_hit_rate == 0.0


def test_cost_by_day_buckets_by_session_local_start_date(indexer, project_dir):
    indexer.index_session(file_path=str(_write_cache_session(project_dir)))
    indexer.index_session(file_path=str(copy_fixture("streamed-duplicate-session", project_dir)))

    rows = _searcher(indexer).cost(by="day")
    expected_days = {
        indexer.conn.execute(
            "SELECT date(start_time, 'localtime') FROM sessions WHERE session_id=?", (sid,)
        ).fetchone()[0]
        for sid in ("cache-session", "streamed-duplicate-session")
    }

    assert {r.row.label for r in rows} == expected_days
    assert sum(r.row.session_count for r in rows) == 2


def test_cost_by_env_groups_by_source_env(indexer, project_dir):
    indexer.index_session(file_path=str(_write_cache_session(project_dir)))

    rows = _searcher(indexer).cost(by="env")

    assert len(rows) == 1
    assert rows[0].row.label == str(project_dir.parent)


def test_cost_since_filters_by_last_activity(indexer, project_dir):
    indexer.index_session(file_path=str(_write_cache_session(project_dir)))  # 2026-04-02
    indexer.index_session(file_path=str(copy_fixture("streamed-duplicate-session", project_dir)))  # 2026-04-01

    rows = _searcher(indexer).cost(by="model", since="2026-04-02")

    assert rows[0].row.session_count == 1
    assert rows[0].row.cache_read_input_tokens == 80


def test_cost_with_price_table_adds_estimated_cost(indexer, project_dir):
    indexer.index_session(file_path=str(_write_cache_session(project_dir)))
    prices = {"claude-sonnet-5": {"input": 3.0, "output": 15.0, "cache_write": 3.75, "cache_read": 0.30}}

    rows = _searcher(indexer).cost(by="project", price_table=prices)

    expected = (20 * 3.0 + 40 * 15.0 + 0 * 3.75 + 80 * 0.30) / 1_000_000
    assert rows[0].estimated_cost == pytest.approx(expected)
    assert rows[0].unpriced_models == ()


def test_cost_with_price_table_ignores_zero_token_unpriced_models(indexer, project_dir):
    """`<synthetic>` carries no tokens, so it has nothing to price and isn't
    reported as unpriced."""
    indexer.index_session(file_path=str(copy_fixture("synthetic-model-session", project_dir)))
    prices = {"claude-sonnet-5-20261001": {"input": 1.0, "output": 1.0}}

    rows = _searcher(indexer).cost(by="project", price_table=prices)

    assert rows[0].estimated_cost == pytest.approx((18 + 12) / 1_000_000)
    assert rows[0].unpriced_models == ()


def test_cost_with_price_table_flags_unpriced_models(indexer, project_dir):
    indexer.index_session(file_path=str(_write_cache_session(project_dir)))
    prices = {"claude-opus": {"input": 15.0, "output": 75.0}}

    rows = _searcher(indexer).cost(by="project", price_table=prices)

    assert rows[0].estimated_cost is None
    assert rows[0].unpriced_models == (MODEL,)


def test_get_price_table_defaults_to_empty(monkeypatch):
    monkeypatch.setattr(config_module, "_cached_config", None)
    monkeypatch.setattr(config_module, "_load_config_file", lambda: {})
    assert config_module.get_price_table() == {}


def test_get_price_table_reads_config(monkeypatch):
    table = {"claude-opus": {"input": 15.0, "output": 75.0}}
    monkeypatch.setattr(config_module, "_cached_config", None)
    monkeypatch.setattr(config_module, "_load_config_file", lambda: {"price_table": table})
    assert config_module.get_price_table() == table


# --- CLI ---


@pytest.fixture
def cost_db(indexer, project_dir):
    indexer.index_session(file_path=str(_write_cache_session(project_dir)))
    return indexer.db_path


def run_cli(monkeypatch, db_path, args):
    monkeypatch.setattr(sys, "argv", ["sessions", "--db-path", str(db_path), *args])
    cli.main()


def test_cli_cost_by_model_omits_cost_column_by_default(cost_db, monkeypatch, capsys):
    monkeypatch.setattr(cli.config, "get_price_table", dict)
    run_cli(monkeypatch, cost_db, ["cost", "--by", "model"])
    out = capsys.readouterr().out
    assert "model" in out
    assert "cache_read" in out
    assert "hit%" in out
    assert MODEL in out
    assert "80.0%" in out
    assert "est_cost" not in out
    assert "$" not in out


def test_cli_cost_shows_cost_column_with_price_table(cost_db, monkeypatch, capsys):
    prices = {"claude-sonnet-5": {"input": 3.0, "output": 15.0, "cache_read": 0.30}}
    monkeypatch.setattr(cli.config, "get_price_table", lambda: prices)
    run_cli(monkeypatch, cost_db, ["cost", "--by", "model"])
    out = capsys.readouterr().out
    assert "est_cost" in out
    assert "$0.0007" in out


def test_cli_cost_week_is_empty_for_old_fixtures(cost_db, monkeypatch, capsys):
    monkeypatch.setattr(cli.config, "get_price_table", dict)
    run_cli(monkeypatch, cost_db, ["cost", "--week"])
    out = capsys.readouterr().out
    assert out == "No token usage in range.\n"


# --- estimate_costs: the pure pricing step shared by cost() and analytics() (D3) ---


def _usage(bucket, model, input_tokens=0, output_tokens=0, total_tokens=None):
    from session_index.records import BucketModelUsage

    return BucketModelUsage(
        bucket=bucket,
        model=model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cache_creation_input_tokens=0,
        cache_read_input_tokens=0,
        total_tokens=input_tokens + output_tokens if total_tokens is None else total_tokens,
    )


def test_estimate_costs_sums_priced_models_per_bucket_by_longest_prefix():
    from session_index.search import estimate_costs

    rows = [
        _usage("p1", "claude-sonnet-5-x", input_tokens=1_000_000),
        _usage("p1", "claude-opus", output_tokens=1_000_000),
        _usage("p2", "claude-sonnet-5-y", output_tokens=2_000_000),
    ]
    prices = {"claude": {"input": 100.0, "output": 10.0}, "claude-sonnet-5": {"input": 3.0, "output": 15.0}}

    costs, unpriced = estimate_costs(rows, prices)

    assert costs == {"p1": pytest.approx(3.0 + 10.0), "p2": pytest.approx(30.0)}
    assert unpriced == {}


def test_estimate_costs_lists_unpriced_models_with_tokens_sorted():
    from session_index.search import estimate_costs

    rows = [
        _usage("p1", "zeta", input_tokens=5),
        _usage("p1", "alpha", output_tokens=1),
        _usage("p1", "<synthetic>"),
        _usage(None, "beta", input_tokens=2),
    ]

    costs, unpriced = estimate_costs(rows, {"claude": {"input": 1.0}})

    assert costs == {}
    assert unpriced == {"p1": ("alpha", "zeta"), None: ("beta",)}
