"""Opt-in synthetic PostgreSQL baseline. No live-service mode or query dumps.

Only the local QA runner can configure the connection. Seeding/churn are
deliberate writes to its disposable database; all ordinary measurements are
read-only. The worker's locking SELECT is measured in a rolled-back transaction.
"""
from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import math
import os
from pathlib import Path
import random
import re
import secrets
from time import perf_counter_ns
from unittest.mock import patch

from tests.local.guard import require_local_qa


class BaselineError(RuntimeError):
    """Fixed diagnostic message; never contains response bodies or SQL bindings."""


MESSAGES = (1000, 10000, 100000, 500000)
CHATS = (20, 100, 250, 500, 1000)
SAMPLES = (3, 5, 10, 15)
DISTRIBUTIONS = ("balanced", "skewed")
PROBE_LIMIT = 51
MARKER = "pg48 synthetic"
TABLES = (
    "users", "chats", "chat_members", "chat_messages", "message_delivery",
    "message_threads", "chat_message_reactions", "outgoing_deliveries",
)
AGGREGATES = """
SELECT relname, n_live_tup, n_dead_tup, n_tup_ins, n_tup_upd, n_tup_hot_upd,
       n_tup_del, autovacuum_count, autoanalyze_count,
       pg_total_relation_size(relid) AS total_bytes,
       pg_relation_size(relid) AS heap_bytes,
       pg_indexes_size(relid) AS index_bytes
FROM pg_stat_user_tables
WHERE relname = ANY(CAST(:tables AS text[]))
ORDER BY relname
"""
# Closed allowlists rather than arbitrary strings, even for known plan keys.
# Unknown nodes/indexes retain numeric metrics; add new known schema names when
# changing the diagnostic target, never copy aliases or expression text.
_PLAN_RELATIONS = frozenset((*TABLES, "media_files", "channels", "outgoing_webhooks"))
_PLAN_INDEXES = frozenset({
    *(name + "_pkey" for name in _PLAN_RELATIONS),
    "ix_users_username", "ix_chat_members_user_id", "uq_chat_member",
    "ix_chat_messages_chat_id", "ix_messages_chat_thread_id", "ix_chat_messages_media_id",
    "ix_media_files_blob_id", "ix_media_files_path", "uq_channels_public_slug",
    "ix_channels_owner_id", "message_delivery_message_id_key", "uq_delivery_request",
    "ix_delivery_chat_version", "uq_thread_chat_root", "ix_chat_reactions_message_id",
    "uq_chat_reaction_per_user", "ix_outgoing_delivery_ready", "ix_outgoing_delivery_message",
    "uq_outgoing_delivery_message", "ix_outgoing_webhooks_bot_id", "ix_outgoing_webhooks_membership",
})
PLAN_TEXT_VALUES = {
    "Relation Name": _PLAN_RELATIONS,
    "Index Name": _PLAN_INDEXES,
    "Join Type": frozenset(("Inner", "Left", "Right", "Full", "Semi", "Anti", "Right Anti", "Right Semi")),
    "Strategy": frozenset(("Plain", "Sorted", "Hashed", "Mixed")),
    "Node Type": frozenset((
        "Result", "ProjectSet", "Append", "Merge Append", "Recursive Union", "BitmapAnd", "BitmapOr",
        "Seq Scan", "Sample Scan", "Index Scan", "Index Only Scan", "Bitmap Index Scan",
        "Bitmap Heap Scan", "Tid Scan", "Tid Range Scan", "Subquery Scan", "Function Scan",
        "Table Function Scan", "Values Scan", "CTE Scan", "Named Tuplestore Scan", "WorkTable Scan",
        "Foreign Scan", "Custom Scan", "Nested Loop", "Merge Join", "Hash Join", "Materialize",
        "Memoize", "Sort", "Incremental Sort", "Group", "Aggregate", "WindowAgg", "Unique",
        "Gather", "Gather Merge", "Hash", "SetOp", "LockRows", "Limit",
    )),
}
WAIT_CATEGORIES = frozenset(("Activity", "BufferPin", "Client", "Extension", "InjectionPoint",
                             "IO", "IPC", "Lock", "LWLock", "Timeout", "none"))
PLAN_NUMERIC_FIELDS = (
    "Actual Rows", "Actual Loops", "Plan Rows", "Actual Startup Time",
    "Actual Total Time", "Total Cost", "Shared Hit Blocks", "Shared Read Blocks",
    "Shared Dirtied Blocks", "Shared Written Blocks", "Local Hit Blocks",
    "Local Read Blocks", "Temp Read Blocks", "Temp Written Blocks",
    "WAL Records", "WAL FPI", "WAL Bytes", "Rows Removed by Filter",
    "Rows Removed by Join Filter", "Heap Fetches", "Workers Planned", "Workers Launched",
)


@dataclass(frozen=True)
class Config:
    seed: int
    messages: int
    chats: int
    distribution: str
    samples: int

    def __post_init__(self):
        if (not 0 <= self.seed < 2**64 or self.messages not in MESSAGES or self.chats not in CHATS
                or self.distribution not in DISTRIBUTIONS or self.samples not in SAMPLES
                or self.messages < self.chats * 10):
            raise BaselineError("Invalid bounded local benchmark configuration")


def workload(config: Config) -> list[int]:
    """Deterministic interleaving, with at least 10 messages in every chat."""
    rng = random.Random(config.seed)
    indexes = list(range(config.chats)) * 10
    remainder = config.messages - len(indexes)
    if config.distribution == "balanced":
        indexes.extend(i % config.chats for i in range(remainder))
    else:
        # Exactly half of additional history in one hot conversation.
        hot = remainder // 2
        indexes.extend([0] * hot)
        indexes.extend(1 + i % (config.chats - 1) for i in range(remainder - hot))
    rng.shuffle(indexes)
    return indexes


def timings(values: list[float]) -> dict:
    """Nearest-rank quantiles; small samples are explicitly descriptive."""
    if not values or any(not math.isfinite(v) or v < 0 for v in values):
        raise BaselineError("Invalid measurement sample")
    ordered = sorted(values)

    def percentile(q):
        return round(ordered[max(0, math.ceil(len(ordered) * q) - 1)], 3)

    return {"samples": len(ordered), "p50_ms": percentile(.5), "p95_ms": percentile(.95),
            "min_ms": round(ordered[0], 3), "max_ms": round(ordered[-1], 3)}


def safe_number(value):
    return type(value) in (int, float) and math.isfinite(value)


def redact_node(node: dict) -> dict:
    """Whitelist metrics and schema identifiers, never conditions, output or SQL."""
    result = {key: node[key] for key in PLAN_NUMERIC_FIELDS if safe_number(node.get(key))}
    for key, allowed in PLAN_TEXT_VALUES.items():
        value = node.get(key)
        if isinstance(value, str) and value in allowed:
            result[key] = value
    if isinstance(node.get("Plans"), list):
        result["Plans"] = [redact_node(child) for child in node["Plans"] if isinstance(child, dict)]
    return result


def redact_plan(value) -> dict:
    if isinstance(value, str):
        value = json.loads(value)
    if (not isinstance(value, list) or len(value) != 1 or not isinstance(value[0], dict)
            or not isinstance(value[0].get("Plan"), dict)):
        raise BaselineError("Unexpected EXPLAIN JSON structure")
    root = value[0]
    result = {key: root[key] for key in ("Planning Time", "Execution Time") if safe_number(root.get(key))}
    return {**result, "Plan": redact_node(root["Plan"])}


def demand(condition, message):
    if not condition:
        raise BaselineError(message)


def require_baseline(env):
    require_local_qa(env)
    demand(env.get("MESSENGER_PG_BASELINE") == "1"
           and bool(re.fullmatch(r"[a-f0-9]{64}", env.get("MESSENGER_QA_DB_CONTAINER", ""))),
           "Use the guarded postgres-baseline runner profile")


def result_json(response, expected, label):
    demand(response.status_code == expected, f"HTTP status mismatch: {label}")
    if expected == 200 or expected == 201:
        body = response.json()
        demand(isinstance(body, dict), f"Invalid response shape: {label}")
        return body
    return None


async def verify_fresh_database(engine):
    from sqlalchemy import text

    # Refuse even a valid-looking environment if it does not contain the runner's
    # freshly bootstrapped database. This runs before synthetic account creation.
    async with engine.connect() as conn:
        async with conn.begin():
            await conn.execute(text("SET TRANSACTION READ ONLY"))
            await conn.execute(text("SET LOCAL statement_timeout = '5s'"))
            database, version = (await conn.execute(text("""
                SELECT current_database(), current_setting('server_version_num')::integer
            """))).one()
            demand(database == "messenger" and 190000 <= version < 200000,
                   "Unexpected disposable database or PostgreSQL major")
            fresh = (await conn.execute(text("""
                SELECT (SELECT count(*) FROM users) = 1
                   AND EXISTS (SELECT 1 FROM users WHERE username=:admin)
                   AND NOT EXISTS (SELECT 1 FROM chats)
                   AND NOT EXISTS (SELECT 1 FROM chat_messages)
                   AND NOT EXISTS (SELECT 1 FROM message_delivery)
                   AND NOT EXISTS (SELECT 1 FROM outgoing_webhooks)
                   AND NOT EXISTS (SELECT 1 FROM outgoing_deliveries)
            """), {"admin": os.environ["ADMIN_USERNAME"]})).scalar_one()
            demand(fresh, "Refusing to seed a non-fresh local database")
    return version


async def synthetic_users(client):
    admin = result_json(await client.post("/auth/login", json={
        "username": os.environ["ADMIN_USERNAME"], "password": os.environ["ADMIN_PASSWORD"],
    }), 200, "admin login")
    admin_headers = {"Authorization": f"Bearer {admin['access_token']}"}
    result = {}
    for role in ("owner", "member", "outsider"):
        code = result_json(await client.post("/auth/invite", headers=admin_headers), 200, "invite")["code"]
        body = await client.post("/auth/register", json={
            "username": f"pg48_{role}", "password": secrets.token_hex(18), "invite_code": code,
        })
        # Existing auth routes return their versioned status; keep the API check strict.
        token = result_json(body, 200, "register")["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        user = result_json(await client.get("/users/me", headers=headers), 200, "profile")
        result[role] = {"id": user["id"], "headers": headers}
    return result


async def copy_records(connection, table, columns, records, *, batch_size=2000):
    """Binary COPY on the runner-owned connection; caller owns transaction."""
    raw = await connection.get_raw_connection()
    driver = raw.driver_connection
    batch = []
    for record in records:
        batch.append(record)
        if len(batch) == batch_size:
            await driver.copy_records_to_table(table, columns=columns, records=batch)
            batch.clear()
    if batch:
        await driver.copy_records_to_table(table, columns=columns, records=batch)


@dataclass(frozen=True)
class Fixture:
    chat_ids: list[int]
    roots: list[int]
    counts: list[int]
    cursors: list[int]
    representative: int
    member_id: int
    outsider_id: int
    message_chat_indexes: list[int]
    allowed_chat_ids: set[int]


async def seed(engine, config, users):
    from app.crypto.service import encrypt_text
    from sqlalchemy import text

    rng = random.Random(config.seed)
    chat_indexes = workload(config)
    counts = [0] * config.chats
    roots = [0] * config.chats
    positions = [[] for _ in range(config.chats)]
    for mid, index in enumerate(chat_indexes, 1):
        counts[index] += 1
        positions[index].append(mid)
        if roots[index] == 0:
            roots[index] = mid
    owner = users["owner"]["id"]
    member = users["member"]["id"]
    outsider = users["outsider"]["id"]
    # Fix time distribution relative to a stable epoch. Webhook readiness uses
    # current time separately because production claims have max age.
    epoch = datetime(2026, 1, 1, tzinfo=timezone.utc)

    async with engine.begin() as conn:
        demand(await conn.scalar(text("SELECT count(*) FROM chats")) == 0
               and await conn.scalar(text("SELECT count(*) FROM chat_messages")) == 0
               and await conn.scalar(text("SELECT count(*) FROM message_delivery")) == 0,
               "Refusing to seed a non-empty conversation database")
        aux = []
        for i in range(24):
            aux.append(await conn.scalar(text("""
                INSERT INTO users(username,password_hash) VALUES (:name,:pw) RETURNING id
            """), {"name": f"pg48_aux_{i}", "pw": secrets.token_hex(32)}))
        bot = await conn.scalar(text("""
            INSERT INTO users(username,password_hash,is_bot)
            VALUES ('pg48_fixture_bot',:pw,true) RETURNING id
        """), {"pw": secrets.token_hex(32)})
        chat_ids = []
        memberships = []
        allowed_chat_ids = set()
        authors = []
        for index in range(config.chats):
            # Last chat is a separate private group, with no benchmark member.
            private = index == config.chats - 1
            creator = outsider if private else owner
            cid = await conn.scalar(text("""
                INSERT INTO chats(type,name,created_by_id,created_at)
                VALUES ('group',:name,:creator,:created) RETURNING id
            """), {"name": f"pg48_group_{index}", "creator": creator, "created": epoch})
            chat_ids.append(cid)
            participants = [creator, *rng.sample(aux, 2 + index % 4)]
            if not private and (index == 0 or index % 4 != 3):
                participants.append(member)
                allowed_chat_ids.add(cid)
            if index == 0:
                participants.append(bot)
            authors.append([uid for uid in participants if uid != bot])
            memberships.extend((cid, uid, "admin" if uid == creator else "member") for uid in participants)
        await copy_records(conn, "chat_members", ("chat_id", "user_id", "role"), memberships)
        await copy_records(conn, "message_threads", ("root_id", "chat_id"), zip(roots, chat_ids))

        def messages():
            local_positions = Counter()
            for mid, index in enumerate(chat_indexes, 1):
                local_positions[index] += 1
                pos = local_positions[index]
                body = f"{MARKER} message {mid} " + ("alpha beta gamma " * (1 + rng.randrange(12)))
                thread = roots[index] if pos > 1 and pos % 7 == 0 else None
                removed = pos > 1 and thread is None and (mid + config.seed) % 17 == 0
                yield (mid, chat_ids[index], rng.choice(authors[index]), encrypt_text(body),
                       epoch + timedelta(seconds=mid), thread, removed)

        await copy_records(conn, "chat_messages",
                           ("id", "chat_id", "sender_id", "content_encrypted", "created_at",
                            "thread_root_id", "is_deleted"), messages())
        await conn.execute(text("""
            INSERT INTO message_delivery(chat_id,message_id) SELECT chat_id,id FROM chat_messages ORDER BY id
        """))
        await conn.execute(text("SELECT setval(pg_get_serial_sequence('chat_messages','id'), :last)"),
                           {"last": config.messages})
        await conn.execute(text("""
            INSERT INTO chat_message_reactions(message_id,user_id,emoji)
            SELECT id,sender_id,'👍' FROM chat_messages WHERE id % 9 = 0 AND NOT is_deleted
        """))
        now = datetime.now(timezone.utc)
        hook = await conn.scalar(text("""
            INSERT INTO outgoing_webhooks(chat_id,bot_id,name,target_url,trigger,secret_encrypted,expires_at)
            VALUES (:chat,:bot,'pg48 fixture','http://127.0.0.1:9','fixture',:secret,:expires)
            RETURNING id
        """), {"chat": chat_ids[0], "bot": bot, "secret": encrypt_text(secrets.token_hex(18)),
               "expires": now + timedelta(hours=2)})
        # Outgoing workers are disabled by the runner. No network request is made.
        await conn.execute(text("""
            INSERT INTO outgoing_deliveries(webhook_id,message_id,created_at,next_attempt_at,state,attempts)
            SELECT :hook,id,:created,:ready,
                   CASE WHEN id % 7 = 0 THEN 'pending' ELSE 'delivered' END,
                   CASE WHEN id % 7 = 0 THEN 0 ELSE 1 END
            FROM chat_messages WHERE chat_id=:chat ORDER BY id LIMIT 2000
        """), {"hook": hook, "created": now-timedelta(seconds=30),
               "ready": now-timedelta(seconds=5), "chat": chat_ids[0]})
        # At least one ready claim even for a very small fixture.
        await conn.execute(text("""
            UPDATE outgoing_deliveries SET state='pending', attempts=0
            WHERE id=(SELECT min(id) FROM outgoing_deliveries)
        """))
        await conn.execute(text("ANALYZE"))
    cursors = [mid_list[max(0, len(mid_list) // 2)] for mid_list in positions]
    # Compare hot/first group against a representative ordinary allowed group.
    representative = 1
    return Fixture(chat_ids, roots, counts, cursors, representative, member, outsider,
                   chat_indexes, allowed_chat_ids)


async def churn(engine, config):
    from app.crypto.service import encrypt_text
    from sqlalchemy import text

    # Update a fixed reproducible subset; keep anchors and recent messages.
    async with engine.begin() as conn:
        params = {"offset": config.seed % 10, "cutoff": int(config.messages * .9),
                  "replacement": encrypt_text(f"{MARKER} edited " + "alpha " * 22)}
        result = await conn.execute(text("""
            UPDATE chat_messages SET content_encrypted=:replacement,
                updated_at=clock_timestamp(),
                is_deleted=is_deleted OR ((id + :offset) % 10 = 0)
            WHERE id < :cutoff AND (id + :offset) % 5 = 0
              AND thread_root_id IS NULL AND id NOT IN (SELECT root_id FROM message_threads)
        """), params)
        changes = result.rowcount
        await conn.execute(text("""
            UPDATE message_delivery SET version=nextval(pg_get_serial_sequence('message_delivery','version'))
            WHERE message_id IN (
                SELECT id FROM chat_messages WHERE id < :cutoff AND (id + :offset) % 5 = 0
                AND thread_root_id IS NULL AND id NOT IN (SELECT root_id FROM message_threads)
            )
        """), params)
        removed = await conn.execute(text("DELETE FROM chat_message_reactions WHERE id % 2 = 0"))
        added = await conn.execute(text("""
            INSERT INTO chat_message_reactions(message_id,user_id,emoji)
            SELECT id,sender_id,'✅' FROM chat_messages WHERE id % 13 = 0 AND NOT is_deleted
            ON CONFLICT DO NOTHING
        """))
        await conn.execute(text("ANALYZE"))
    demand(changes > 0, "Synthetic churn changed no messages")
    return {"edited_or_soft_deleted": changes, "reactions_removed": removed.rowcount,
            "reactions_added": added.rowcount}


class CaptureSession:
    """Capture a production repository's SELECT without doing any write."""
    statement = None

    async def execute(self, statement):
        demand(self.statement is None and statement.is_select, "Expected one repository SELECT")
        self.statement = statement
        return self

    async def scalar(self, statement):
        await self.execute(statement)
        return None

    def all(self):
        return []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False


async def statements(fixture):
    from app.repositories.chat.chat_repo import ChatRepo
    from app.repositories.chat.delivery_repo import DeliveryRepo
    from app.repositories.chat.message_repo import MessageRepo
    from app.repositories.chat.search_repo import SearchRepo
    from app.services import outgoing_webhook_worker

    hot, ordinary = fixture.chat_ids[0], fixture.chat_ids[fixture.representative]
    viewer = fixture.member_id
    cases = (
        ("chat_list", lambda db: ChatRepo(db).get_user_chats_with_details(viewer), False),
        ("history_hot_latest", lambda db: MessageRepo(db).get_history_with_details(
            hot, None, PROBE_LIMIT, timeline_only=True, viewer_id=viewer), False),
        ("history_hot_cursor", lambda db: MessageRepo(db).get_history_with_details(
            hot, fixture.cursors[0], PROBE_LIMIT, timeline_only=True, viewer_id=viewer), False),
        ("history_ordinary", lambda db: MessageRepo(db).get_history_with_details(
            ordinary, None, PROBE_LIMIT, timeline_only=True, viewer_id=viewer), False),
        ("history_denied", lambda db: MessageRepo(db).get_history_with_details(
            hot, None, PROBE_LIMIT, timeline_only=True, viewer_id=fixture.outsider_id), False),
        ("thread_history", lambda db: MessageRepo(db).get_history_with_details(
            hot, None, PROBE_LIMIT, thread_root_id=fixture.roots[0], viewer_id=viewer), False),
        ("thread_list", lambda db: MessageRepo(db).list_threads(hot, viewer, None, PROBE_LIMIT), False),
        # DeliveryRepo is a SQL cursor primitive: its service enforces membership.
        ("changes_page", lambda db: DeliveryRepo(db).page(hot, 0, 2**63 - 1, PROBE_LIMIT), False),
        ("search_global", lambda db: SearchRepo(db).candidates(viewer, None, None, 251), False),
        ("search_scoped", lambda db: SearchRepo(db).candidates(viewer, hot, fixture.cursors[0], 251), False),
    )
    result = []
    for name, create, lock in cases:
        cap = CaptureSession()
        await create(cap)
        demand(cap.statement is not None, "Repository query was not captured")
        result.append((name, cap.statement, lock))

    # Obtain exactly the real worker's readiness SELECT rather than a copy.
    # A fake scalar(None) makes claim_next return without UPDATE or commit.
    cap = CaptureSession()
    with patch.object(outgoing_webhook_worker, "AsyncSessionLocal", lambda: cap):
        demand(await outgoing_webhook_worker.claim_next() is None, "Unexpected fake claim")
    demand(cap.statement is not None, "Worker readiness statement missing")
    result.append(("webhook_claim_select", cap.statement, True))
    return result


async def sql_probe(engine, statement, name, locking, samples):
    from sqlalchemy import event, text

    durations = []
    first = None
    count = None
    plan = None

    async with engine.connect() as conn:
        for index in range(samples + 1):
            transaction = await conn.begin()
            recorded = []

            def capture(_conn, _cur, sql, bindings, _context, many):
                demand(not many and sql.lstrip().upper().startswith("SELECT "), "Unexpected measured SQL")
                recorded.append((sql, bindings))

            try:
                # The worker's SELECT FOR UPDATE is not permitted in a read-only
                # transaction. Run it only on synthetic data and always rollback.
                if not locking:
                    await conn.execute(text("SET TRANSACTION READ ONLY"))
                await conn.execute(text("SET LOCAL statement_timeout = '15s'"))
                await conn.execute(text("SET LOCAL lock_timeout = '2s'"))
                if index == 0:
                    event.listen(conn.sync_connection, "before_cursor_execute", capture)
                try:
                    t0 = perf_counter_ns()
                    rows = (await conn.execute(statement)).all()
                    elapsed = (perf_counter_ns() - t0) / 1e6
                finally:
                    if index == 0:
                        event.remove(conn.sync_connection, "before_cursor_execute", capture)
                if count is None:
                    count = len(rows)
                demand(len(rows) == count, "Synthetic row count changed during SQL measurement")
                if index == 0:
                    first = elapsed
                    demand(len(recorded) == 1, "Expected precisely one measured statement")
                    sql, args = recorded.pop()
                    explained = await conn.exec_driver_sql(
                        "EXPLAIN (ANALYZE, BUFFERS, WAL, SETTINGS, FORMAT JSON, TIMING OFF) " + sql, args,
                    )
                    plan = redact_plan(explained.scalar_one())
                else:
                    durations.append(elapsed)
            finally:
                await transaction.rollback()
    demand((count == 0) if name == "history_denied" else (count > 0),
           f"Unexpected SQL fixture row count: {name}")
    return {"rows": count, "first_ms": round(first, 3), "read_only": not locking,
            "warm": timings(durations), "explain": plan}


async def aggregates(engine):
    from sqlalchemy import text

    async with engine.connect() as conn:
        async with conn.begin():
            await conn.execute(text("SET TRANSACTION READ ONLY"))
            await conn.execute(text("SET LOCAL statement_timeout = '10s'"))
            rows = (await conn.execute(text(AGGREGATES), {"tables": list(TABLES)})).mappings().all()
            database = (await conn.execute(text("""
                SELECT xact_commit, xact_rollback, blks_read, blks_hit,
                       temp_files, temp_bytes, deadlocks
                FROM pg_stat_database WHERE datname=current_database()
            """))).mappings().one()
            wal = (await conn.execute(text("SELECT wal_records, wal_fpi, wal_bytes::bigint FROM pg_stat_wal"))).mappings().one()
            waits = (await conn.execute(text("""
                SELECT coalesce(wait_event_type, 'none') AS category, count(*) AS sessions
                FROM pg_stat_activity WHERE datname=current_database() AND pid<>pg_backend_pid()
                GROUP BY 1 ORDER BY 1
            """))).mappings().all()
    # These are cumulative snapshots, not per-query costs. No query text or role names.
    safe_waits = Counter()
    for row in waits:
        category = row["category"] if row["category"] in WAIT_CATEGORIES else "other"
        safe_waits[category] += row["sessions"]
    return {"tables": [dict(row) for row in rows], "database": dict(database),
            "wal": dict(wal), "wait_categories": [
                {"category": category, "sessions": count} for category, count in sorted(safe_waits.items())
            ]}


async def api_probes(client, fixture, users, samples):
    hot, hidden = fixture.chat_ids[0], fixture.chat_ids[-1]
    root = fixture.roots[0]
    member, outsider = users["member"]["headers"], users["outsider"]["headers"]
    # No mark_read side effect, and POST search is bounded by the existing rate limiter.
    cases = {
        "chat_list": ("GET", "/chats/", {}, "chats"),
        "history": ("GET", f"/chats/{hot}/messages", {"params": {"scope": "timeline", "mark_read": False}}, "messages"),
        "history_cursor": ("GET", f"/chats/{hot}/messages", {"params": {"scope": "timeline", "mark_read": False,
                            "cursor": fixture.cursors[0]}}, "messages"),
        "thread_history": ("GET", f"/chats/{hot}/threads/{root}/messages", {}, "messages"),
        "changes": ("GET", f"/chats/{hot}/changes", {"params": {"after": 0}}, "messages"),
        "search": ("POST", "/search/messages", {"json": {"q": MARKER, "limit": 30}}, "results"),
    }
    result = {}
    for name, (method, path, kwargs, field) in cases.items():
        durations = []
        first = None
        count = None
        for index in range(samples + 1):
            t0 = perf_counter_ns()
            response = await client.request(method, path, headers=member, **kwargs)
            data = result_json(response, 200, name)
            rows = data.get(field)
            demand(isinstance(rows, list) and rows, f"Missing authorized fixture rows: {name}")
            if field == "chats":
                ids = {row["id"] for row in rows}
                demand(hot in ids and ids == fixture.allowed_chat_ids, "Chat list ACL mismatch")
            elif field == "results":
                demand(all(row["chat_id"] in fixture.allowed_chat_ids
                           and 0 < row["message_id"] <= len(fixture.message_chat_indexes)
                           and fixture.chat_ids[fixture.message_chat_indexes[row["message_id"] - 1]] == row["chat_id"]
                           and MARKER in row["excerpt"] for row in rows), "Search ACL/content mismatch")
            else:
                demand(all(0 < row["id"] <= len(fixture.message_chat_indexes)
                           and fixture.message_chat_indexes[row["id"] - 1] == 0
                           and MARKER in row["content"] for row in rows),
                       f"History/changes ACL or decryption mismatch: {name}")
                ids = [row["id"] for row in rows]
                demand(len(ids) == len(set(ids)), f"Repeated message IDs: {name}")
                if name in ("history", "history_cursor"):
                    demand(all(row.get("thread_root_id") is None for row in rows), "Timeline included thread replies")
                    demand(ids == sorted(ids, reverse=True), "History order mismatch")
                    if name == "history_cursor":
                        demand(all(mid < fixture.cursors[0] for mid in ids), "Cursor boundary mismatch")
                elif name == "thread_history":
                    demand(data["root_id"] == root and data["root"]["id"] == root
                           and all(row.get("thread_root_id") == root for row in rows), "Thread mismatch")
                elif name == "changes":
                    deleted = data.get("deleted_ids")
                    demand(isinstance(deleted, list) and all(0 < mid <= len(fixture.message_chat_indexes)
                           and fixture.message_chat_indexes[mid - 1] == 0 for mid in deleted)
                           and not set(deleted).intersection(ids), "Change tombstone ACL mismatch")
            if count is None:
                count = len(rows)
            demand(len(rows) == count, f"API fixture row count changed: {name}")
            elapsed = (perf_counter_ns() - t0) / 1e6
            if index == 0:
                first = elapsed
            else:
                durations.append(elapsed)
        result[name] = {"rows": count, "first_ms": round(first, 3), "warm": timings(durations)}
    # Both users must be denied access to the other's group, including search.
    for role, headers, cid, root_id in (("outsider", outsider, hot, root),
                                        ("member", member, hidden, fixture.roots[-1])):
        for method, path, kwargs in (
            ("GET", f"/chats/{cid}/messages", {"params": {"mark_read": False}}),
            ("GET", f"/chats/{cid}/changes", {"params": {"after": 0}}),
            ("GET", f"/chats/{cid}/threads/{root_id}/messages", {}),
            ("POST", "/search/messages", {"json": {"chat_id": cid, "q": MARKER}}),
        ):
            result_json(await client.request(method, path, headers=headers, **kwargs), 403, f"ACL {role}")
    restricted = result_json(await client.post("/search/messages", headers=outsider, json={
        "q": MARKER, "limit": 30,
    }), 200, "outsider global search")["results"]
    demand(bool(restricted) and all(row["chat_id"] == hidden
           and 0 < row["message_id"] <= len(fixture.message_chat_indexes)
           and fixture.message_chat_indexes[row["message_id"] - 1] == len(fixture.chat_ids) - 1
           for row in restricted), "Outsider global search ACL mismatch")
    return {"endpoints": result, "acl_denials_verified": 8, "outsider_global_search_verified": True}


async def run_baseline(config, report_path):
    require_baseline(os.environ)
    import httpx
    from app.core.database import engine

    try:
        # Check before permitting a request/transaction or opening the output.
        demand(report_path.name == "postgres-baseline.json" and report_path.parent.is_dir()
               and not report_path.exists(), "Refusing invalid or existing diagnostic report")
        report = {"format": 1, "fixture": {"seed": config.seed, "messages": config.messages,
                  "chats": config.chats, "distribution": config.distribution, "samples": config.samples},
                  "limitations": ["synthetic group chats with no media", "serial measurements",
                                  "first pass is not a cold-cache measurement",
                                  "plans and bindings are not logged", "no production tuning"],
                  "phases": {}}
        async with httpx.AsyncClient(base_url=os.environ["BASE_URL"], timeout=20, trust_env=False) as client:
            print("Verifying fresh disposable database", flush=True)
            report["postgres_version_num"] = await verify_fresh_database(engine)
            print("Preparing synthetic accounts and fixtures", flush=True)
            users = await synthetic_users(client)
            fixture = await seed(engine, config, users)
            report["fixture"]["min_chat_messages"] = min(fixture.counts)
            report["fixture"]["max_chat_messages"] = max(fixture.counts)
            for phase in ("before_churn", "after_churn"):
                print(f"Measuring {phase}", flush=True)
                if phase == "after_churn":
                    report["churn"] = await churn(engine, config)
                data = {"aggregates_before": await aggregates(engine), "sql": {}}
                for name, statement, locking in await statements(fixture):
                    data["sql"][name] = await sql_probe(engine, statement, name, locking, config.samples)
                data["http"] = await api_probes(client, fixture, users, config.samples)
                data["aggregates_after"] = await aggregates(engine)
                report["phases"][phase] = data
        # The report deliberately contains only whitelisted schema names, metrics,
        # synthetic fixture sizes and fixed labels, not request/response payloads.
        with report_path.open("x", encoding="utf-8") as file:
            json.dump(report, file, indent=2, allow_nan=False)
            file.write("\n")
        print("PASS: synthetic SQL/HTTP baseline, churn and membership denials", flush=True)
    finally:
        await engine.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--messages", type=int, choices=MESSAGES, required=True)
    parser.add_argument("--chats", type=int, choices=CHATS, required=True)
    parser.add_argument("--distribution", choices=DISTRIBUTIONS, required=True)
    parser.add_argument("--samples", type=int, choices=SAMPLES, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    try:
        config = Config(int(os.environ["MESSENGER_QA_SEED"]), args.messages, args.chats,
                        args.distribution, args.samples)
        asyncio.run(run_baseline(config, args.report))
    except BaselineError as error:
        print(f"Baseline failed: {error}", flush=True)
        raise SystemExit(1) from None
    except Exception as error:
        # SQLAlchemy/httpx exceptions can embed bindings, SQL or URLs.
        # Deliberately do not dump the exception text or traceback.
        print(f"Baseline failed ({type(error).__name__})", flush=True)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
