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


def test_prepared_explain_rejects_non_synthetic_identifiers_and_bindings():
    from tests.local.postgres_baseline import prepared_explain_sql

    assert prepared_explain_sql("__asyncpg_stmt_1af__", (42, 51, ".bin")) == (
        'EXPLAIN (ANALYZE, BUFFERS, WAL, SETTINGS, FORMAT JSON, TIMING OFF) EXECUTE '
        '"__asyncpg_stmt_1af__"(42, 51, \'.bin\')'
    )
    for name in ('"unsafe"', "__asyncpg_stmt_z__", "__asyncpg_stmt_1__;DROP", "outside"):
        with pytest.raises(BaselineError, match="prepared statement name"):
            prepared_explain_sql(name, (1,))
    for values in (("fake secret",), ("'; DROP TABLE x;--",), (True,), (None,),
                   (-1,), (2**63,), (), tuple(range(17))):
        with pytest.raises(BaselineError, match="prepared argument"):
            prepared_explain_sql("__asyncpg_stmt_1__", values)


def test_query_study_bounds_and_rotates_each_prepared_mode():
    from tests.local.postgres_baseline import STUDY_MODES, study_config, study_mode_order

    study_config(Config(48, 10000, 100, "skewed", 10))
    for config in (Config(48, 500000, 250, "skewed", 15), Config(48, 10000, 500, "balanced", 10),
                   Config(48, 1000, 20, "balanced", 5)):
        with pytest.raises(BaselineError, match="bounded"):
            study_config(config)
    for phase in (0, 1):
        for query in range(7):
            orders = [study_mode_order(seed, phase, query) for seed in range(48, 51)]
            assert all(set(order) == set(STUDY_MODES) for order in orders)
            assert {order[0] for order in orders} == set(STUDY_MODES)


def test_authorized_and_denied_history_reuse_exact_prepared_sql_shape(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://localhost/unused")
    monkeypatch.setenv("JWT_SECRET", "unused")
    monkeypatch.setenv("CRYPTO_KEY", "0" * 64)
    from sqlalchemy.dialects.postgresql.asyncpg import PGDialect_asyncpg
    from app.repositories.chat.member_repo import MemberRepo
    from app.repositories.chat.message_repo import MessageRepo

    async def verify():
        compiled = []
        for chat, user in ((1, 2), (3, 2), (1, 4)):
            cap = CaptureSession()
            await MessageRepo(cap).get_history_with_details(chat, None, 51, timeline_only=True, viewer_id=user)
            sql = cap.statement.compile(dialect=PGDialect_asyncpg())
            compiled.append((str(sql), tuple(sql.params[k] for k in sql.positiontup)))
        assert len({sql for sql, _ in compiled}) == 1
        assert len({args for _, args in compiled}) == 3
        guard = CaptureSession()
        assert await MemberRepo(guard).get_single_member(1, 4) is None
        assert guard.statement.is_select

    asyncio.run(verify())


def test_prepared_counter_probe_selects_exact_statement_and_only_numeric_counts():
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, Mock
    from tests.local.postgres_baseline import prepared_counters

    async def verify():
        conn = Mock()
        result = Mock()
        conn.execute = AsyncMock(return_value=result)
        result.all.return_value = [SimpleNamespace(name="__asyncpg_stmt_1__", generic_plans=4, custom_plans=5)]
        name, counts = await prepared_counters(conn, "SELECT synthetic")
        assert name == "__asyncpg_stmt_1__" and counts == {"generic":4,"custom":5}
        assert conn.execute.await_args.args[1] == {"statement":"SELECT synthetic"}
        result.all.return_value = []
        with pytest.raises(BaselineError, match="exact driver-prepared"):
            await prepared_counters(conn, "SELECT synthetic")

    asyncio.run(verify())


def test_redacted_explain_jit_contains_only_allowed_numeric_and_boolean_fields():
    cleaned = redact_plan([{"Plan":{"Node Type":"Result"}, "JIT":{
        "Functions":4,"Options":{"Inlining":True,"Optimization":"hidden","private":"secret"},
        "Timing":{"Generation":1.0,"Total":3.0,"Unknown":"secret"},"Query":"secret",
    }}])
    assert cleaned["JIT"] == {"Functions":4,"Options":{"Inlining":True},"Timing":{"Generation":1.0,"Total":3.0}}
    assert "secret" not in json.dumps(cleaned) and "hidden" not in json.dumps(cleaned)


def test_query_study_requires_exact_v1_forbidden_envelope():
    from unittest.mock import Mock
    from tests.local.postgres_baseline import require_denied_envelope

    response = Mock(status_code=403)
    response.json.return_value = {"error":{"code":"forbidden","message":"Not a member"}, "detail":"Not a member"}
    require_denied_envelope(response, "denied_hot")
    for payload in ({"detail":"Not a member"}, {"error":{"code":"forbidden","message":"Not a member"},
                                               "detail":"Not a member", "messages":[]},
                    {"error":{"code":"forbidden","message":"unapproved"}, "detail":"unapproved"}):
        response.json.return_value = payload
        with pytest.raises(BaselineError, match="Unexpected|unexpectedly"):
            require_denied_envelope(response, "denied_hot")


def test_history_membership_gate_is_uncorrelated_and_internal_projection_unchanged(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://localhost/unused")
    monkeypatch.setenv("JWT_SECRET", "unused")
    monkeypatch.setenv("CRYPTO_KEY", "0" * 64)
    from sqlalchemy.dialects.postgresql.asyncpg import PGDialect_asyncpg
    from app.repositories.chat.message_repo import MessageRepo

    async def verify():
        gated, unguarded = CaptureSession(), CaptureSession()
        await MessageRepo(gated).get_history_with_details(3, None, 51, timeline_only=True, viewer_id=42)
        await MessageRepo(unguarded).get_history_with_details(3, None, 51, timeline_only=True)
        sql = str(gated.statement.compile(dialect=PGDialect_asyncpg()))
        plain = str(unguarded.statement.compile(dialect=PGDialect_asyncpg()))
        assert "EXISTS (SELECT 1" in sql and "JOIN chat_members" not in sql
        membership = sql.split("EXISTS (SELECT 1",1)[1].split(")",1)[0]
        assert "FROM chat_members" in membership and "chat_messages" not in membership
        assert "chat_members.chat_id" in membership and "chat_members.user_id" in membership
        assert "chat_members" not in plain
        assert tuple(gated.statement.selected_columns.keys()) == tuple(unguarded.statement.selected_columns.keys())

    asyncio.run(verify())
