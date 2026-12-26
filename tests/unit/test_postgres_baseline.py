"""Pure unit checks for the opt-in PostgreSQL diagnostic harness."""
from collections import Counter
import asyncio
import json
from pathlib import Path
import tempfile

import pytest

from tests.local.postgres_baseline import (
    BaselineError, CaptureSession, Config, redact_plan, require_baseline,
    timings, workload,
)


def test_fixture_is_seeded_bounded_and_interleaved():
    balanced = Config(42, 1000, 20, "balanced", 3)
    distribution = workload(balanced)
    assert distribution == workload(balanced)
    assert distribution != workload(Config(43, 1000, 20, "balanced", 3))
    assert len(distribution) == 1000
    assert Counter(distribution) == {i: 50 for i in range(20)}
    skewed = workload(Config(42, 1000, 20, "skewed", 3))
    counts = Counter(skewed)
    assert sum(counts.values()) == 1000 and min(counts.values()) >= 10
    assert counts[0] == 410
    with pytest.raises(BaselineError, match="bounded"):
        Config(42, 1000, 500, "balanced", 15)


def test_percentiles_are_nearest_rank_and_small_sample_count_is_explicit():
    result = timings([20, 1, 3, 10, 4])
    assert result == {"samples": 5, "p50_ms": 4.0, "p95_ms": 20.0, "min_ms": 1.0, "max_ms": 20.0}
    assert timings(list(range(1, 101)))["p95_ms"] == 95.0
    for invalid in ([], [float("nan")], [-1], [float("inf")]):
        with pytest.raises(BaselineError):
            timings(invalid)


def test_redacted_explain_excludes_statement_settings_literal_and_filter_fields():
    raw = [{
        "Query Text": "SELECT secret FROM table",
        "Planning Time": 0.1,
        "Execution Time": 1.0,
        "Settings": {"application_name": "secret from client"},
        "Plan": {
            "Node Type": "Nested Loop", "Actual Rows": 2, "Actual Loops": 1,
            "Output": ["private username"], "Filter": "text = 'secret'",
            "Plans": [{
                "Node Type": "Index Scan", "Relation Name": "chat_messages",
                "Index Name": "ix_chat_messages_chat_id", "Shared Hit Blocks": 8,
                "Index Cond": "chat_id = 123", "Actual Rows": 2,
                "Actual Loops": 1, "WAL Bytes": 0,
            }],
        },
    }]
    expected = {
        "Planning Time": 0.1, "Execution Time": 1.0,
        "Plan": {"Node Type": "Nested Loop", "Actual Rows": 2, "Actual Loops": 1,
                 "Plans": [{"Node Type": "Index Scan", "Relation Name": "chat_messages",
                            "Index Name": "ix_chat_messages_chat_id", "Shared Hit Blocks": 8,
                            "Actual Rows": 2, "Actual Loops": 1, "WAL Bytes": 0}]},
    }
    assert redact_plan(raw) == expected
    assert redact_plan(json.dumps(raw)) == expected
    with pytest.raises(BaselineError):
        redact_plan([{"Unexpected": "schema"}])


def test_guard_rejects_missing_disposable_environment_before_usage():
    with pytest.raises(RuntimeError, match="opt-in"):
        require_baseline({})
    with tempfile.TemporaryDirectory(prefix="messenger-local-qa-") as directory:
        root = Path(directory)
        (root / "media").mkdir()
        (root / ".qa-marker").write_text("a" * 64)
        env = {
            "MESSENGER_LOCAL_QA": "1", "MESSENGER_LOCAL_QA_ROOT": directory,
            "MESSENGER_LOCAL_QA_NONCE": "a" * 64, "MEDIA_DIR": str(root / "media"),
            "BASE_URL": "http://127.0.0.1:49153/api/v1",
            "SECOND_BASE_URL": "http://127.0.0.1:49154/api/v1",
            "DATABASE_URL": "postgresql+asyncpg://synthetic@127.0.0.1:49155/messenger",
            "REDIS_URL": "redis://127.0.0.1:49156/0",
        }
        with pytest.raises(BaselineError, match="guarded"):
            require_baseline(env)
        env.update(MESSENGER_PG_BASELINE="1", MESSENGER_QA_DB_CONTAINER="b" * 64)
        require_baseline(env)  # validation only, no connections
        with pytest.raises(RuntimeError, match="non-disposable"):
            require_baseline({**env, "DATABASE_URL": "postgresql+asyncpg://synthetic@127.0.0.1:5432/messenger"})
        with pytest.raises(BaselineError, match="guarded"):
            require_baseline({**env, "MESSENGER_QA_DB_CONTAINER": "bad-id"})
        with pytest.raises(RuntimeError, match="marker mismatch"):
            require_baseline({**env, "MESSENGER_LOCAL_QA_NONCE": "c" * 64})


def test_statement_capture_rejects_write_and_multiple_queries():
    from sqlalchemy import literal, select, update, table, column

    async def check():
        cap = CaptureSession()
        with pytest.raises(BaselineError):
            await cap.execute(update(table("synthetic", column("x"))).values(x=1))
        statement = select(literal(1))
        assert await cap.execute(statement) is cap
        assert cap.statement is statement
        assert cap.all() == []
        with pytest.raises(BaselineError):
            await cap.scalar(statement)

    asyncio.run(check())


def test_redacted_explain_rejects_secret_values_even_under_known_fields():
    # A value that looks like an identifier, not only a quoted SQL literal,
    # must not escape through a whitelisted EXPLAIN key.
    synthetic_secret = "fake_test_secret_123"
    plan = [{"Planning Time": synthetic_secret, "Query Identifier": synthetic_secret,
             "Plan": {"Node Type": synthetic_secret, "Relation Name": synthetic_secret,
                      "Index Name": synthetic_secret, "Join Type": synthetic_secret,
                      "Actual Rows": synthetic_secret, "Filter": synthetic_secret,
                      "Plans": [{"Node Type": "Seq Scan", "Relation Name": "chat_messages",
                                 "Strategy": synthetic_secret, "Shared Hit Blocks": 7,
                                 "Output": [synthetic_secret]}]}}]
    cleaned = redact_plan(plan)
    assert cleaned == {"Plan": {"Plans": [{"Node Type": "Seq Scan", "Relation Name": "chat_messages",
                                          "Shared Hit Blocks": 7}]}}
    assert synthetic_secret not in json.dumps(cleaned)
