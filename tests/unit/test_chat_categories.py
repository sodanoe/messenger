"""Private category schema and service behavior on a synthetic in-memory DB."""
import asyncio
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import create_engine, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateTable

from app.models.chat import ChatMember
from app.models.chat_category import ChatCategory
from app.schemas.chat_category import CategoryAssignmentRequest, CategoryNameRequest, CategoryOrderRequest
from app.services.chat_category_service import ChatCategoryService, EMPTY_REVISION


@pytest.mark.parametrize("name", ["", "  ", "x" * 41, "two\nlines", "bad\x00name"])
def test_name_validation(name):
    with pytest.raises(ValidationError):
        CategoryNameRequest(expected_revision=str(EMPTY_REVISION), name=name)


def test_normalized_name_and_strict_ids():
    assert CategoryNameRequest(expected_revision=str(EMPTY_REVISION), name="  cafe\u0301  ").name == "café"
    for ids in ([1, 1], [True], ["1"], [0], [2**31], list(range(1, 32))):
        with pytest.raises(ValidationError):
            CategoryOrderRequest(expected_revision=str(EMPTY_REVISION), category_ids=ids)
    with pytest.raises(ValidationError):
        CategoryAssignmentRequest(expected_revision=str(EMPTY_REVISION), category_id=True)
    with pytest.raises(ValidationError):
        CategoryNameRequest(name="Missing revision")
    with pytest.raises(ValidationError):
        CategoryAssignmentRequest(expected_revision=str(EMPTY_REVISION), category_id=None, user_id=2)


def test_postgres_constraints_preserve_owner_and_allow_atomic_reordering():
    category_ddl = str(CreateTable(ChatCategory.__table__).compile(dialect=postgresql.dialect()))
    member_ddl = str(CreateTable(ChatMember.__table__).compile(dialect=postgresql.dialect()))
    assert "UNIQUE (user_id, id)" in category_ddl
    assert "UNIQUE (user_id, name_key)" in category_ddl
    assert "UNIQUE (user_id, position) DEFERRABLE INITIALLY DEFERRED" in category_ddl
    assert "FOREIGN KEY(user_id, category_id) REFERENCES chat_categories (user_id, id)" in member_ddl


class AsyncTestSession:
    """Adapt a synchronous, in-memory test session; no server or sockets."""
    def __init__(self, session):
        self.session = session

    def add(self, row):
        self.session.add(row)

    async def get(self, *args, **kwargs):
        return self.session.get(*args, **kwargs)

    async def scalar(self, query):
        return self.session.scalar(query)

    async def scalars(self, query):
        return self.session.scalars(query)

    async def execute(self, query):
        return self.session.execute(query)

    async def delete(self, row):
        self.session.delete(row)

    async def flush(self):
        self.session.flush()

    async def commit(self):
        self.session.commit()

    async def rollback(self):
        self.session.rollback()


@pytest.fixture
def synthetic_db():
    engine = create_engine("sqlite:///:memory:")
    # SQLite cannot model deferred unique positions or PostgreSQL row locks.
    # This fixture runs actual generated queries and checks data preservation;
    # deferred uniqueness/locking are covered by DDL and disposable API gates.
    with engine.begin() as conn:
        for ddl in (
            "PRAGMA foreign_keys=ON",
            "CREATE TABLE users(id INTEGER PRIMARY KEY, is_active BOOLEAN, is_bot_mfa BOOLEAN)",
            "CREATE TABLE chats(id INTEGER PRIMARY KEY, archived BOOLEAN)",
            "CREATE TABLE chat_category_layouts(user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE, revision CHAR(32) NOT NULL)",
            "CREATE TABLE chat_categories(id INTEGER PRIMARY KEY, user_id INTEGER REFERENCES users(id) ON DELETE CASCADE, name TEXT NOT NULL, name_key TEXT NOT NULL, position INTEGER NOT NULL, UNIQUE(user_id,id), UNIQUE(user_id,name_key))",
            "CREATE TABLE chat_members(id INTEGER PRIMARY KEY, chat_id INTEGER REFERENCES chats(id) ON DELETE CASCADE, user_id INTEGER REFERENCES users(id) ON DELETE CASCADE, role TEXT, channel_author BOOLEAN, last_read_message_id INTEGER, hidden BOOLEAN, favorite BOOLEAN, notifications_muted BOOLEAN, manual_unread_token CHAR(32), category_id INTEGER, UNIQUE(chat_id,user_id), FOREIGN KEY(user_id,category_id) REFERENCES chat_categories(user_id,id))",
            "CREATE TABLE chat_messages(id INTEGER PRIMARY KEY, chat_id INTEGER REFERENCES chats(id) ON DELETE CASCADE, content TEXT)",
            "INSERT INTO users VALUES (1,1,0),(2,1,0),(3,0,0)",
            "INSERT INTO chats VALUES(10,0),(11,1),(12,0)",
            "INSERT INTO chat_members VALUES(1,10,1,'member',0,40,0,1,0,NULL,NULL),(2,10,2,'member',0,30,0,0,0,NULL,NULL),(3,11,1,'admin',0,50,1,0,0,NULL,NULL),(4,12,2,'member',0,60,0,0,0,NULL,NULL)",
            "INSERT INTO chat_messages VALUES(100,10,'synthetic message'),(101,11,'synthetic archived message')",
        ):
            conn.exec_driver_sql(ddl)
    with Session(engine, expire_on_commit=False) as session:
        yield AsyncTestSession(session)
    engine.dispose()


def test_category_crud_assignment_revision_privacy_and_membership_lifecycle(synthetic_db):
    async def exercise():
        svc = ChatCategoryService(synthetic_db)
        with patch("app.services.chat_category_service.publish", AsyncMock()) as publish:
            initial = await svc.get(1)
            assert initial == {"revision": EMPTY_REVISION, "categories": [], "assignments": []}
            first = await svc.create(1, "  Работа  ", initial["revision"])
            a = first["categories"][0]["id"]
            assert first["categories"] == [{"id": a, "name": "Работа", "position": 0}]
            assert first["revision"] != EMPTY_REVISION
            publish.assert_awaited_once_with(1, {"type": "chat_categories_updated", "user_id": 1})
            with pytest.raises(HTTPException) as duplicate:
                await svc.create(1, "рАБОТА", first["revision"])
            assert duplicate.value.status_code == 409
            await synthetic_db.rollback()
            with pytest.raises(HTTPException) as stale:
                await svc.rename(1, a, "Stale", EMPTY_REVISION)
            assert stale.value.status_code == 409
            await synthetic_db.rollback()
            second = await svc.create(1, "Друзья", first["revision"])
            b = second["categories"][1]["id"]
            ordered = await svc.reorder(1, [b, a], second["revision"])
            assert ordered["categories"] == [
                {"id": b, "name": "Друзья", "position": 0},
                {"id": a, "name": "Работа", "position": 1},
            ]
            for bad_order in ([a], [b, b], [a, 999]):
                with pytest.raises(HTTPException) as invalid:
                    await svc.reorder(1, bad_order, ordered["revision"])
                assert invalid.value.status_code == 422
                await synthetic_db.rollback()
            same = await svc.reorder(1, [b, a], ordered["revision"])
            assert same["revision"] == ordered["revision"]
            assigned = await svc.assign(1, 10, a, same["revision"])
            assert assigned["assignments"] == [{"chat_id": 10, "category_id": a}]
            archived = await svc.assign(1, 11, a, assigned["revision"])
            assert [item["chat_id"] for item in archived["assignments"]] == [10, 11]
            # User 2 may create the same display name, but their shared chat
            # membership has independent assignment state.
            peer = await svc.create(2, "Работа", (await svc.get(2))["revision"])
            peer_id = peer["categories"][0]["id"]
            peer = await svc.assign(2, 10, peer_id, peer["revision"])
            assert peer["assignments"] == [{"chat_id": 10, "category_id": peer_id}]
            with pytest.raises(HTTPException) as foreign:
                await svc.assign(1, 10, peer_id, archived["revision"])
            assert foreign.value.status_code == 404
            await synthetic_db.rollback()
            with pytest.raises(HTTPException) as nonmember:
                await svc.assign(1, 12, a, archived["revision"])
            assert nonmember.value.status_code == 404
            await synthetic_db.rollback()
            with pytest.raises(HTTPException) as foreign_delete:
                await svc.delete(1, peer_id, archived["revision"])
            assert foreign_delete.value.status_code == 404
            await synthetic_db.rollback()
            renamed = await svc.rename(1, a, "Проекты", archived["revision"])
            assert renamed["categories"][1]["id"] == a
            assert renamed["categories"][1]["name"] == "Проекты"
            deleted = await svc.delete(1, a, renamed["revision"])
            assert deleted["categories"] == [{"id": b, "name": "Друзья", "position": 0}]
            assert not deleted["assignments"]
            assert await svc.get(2) == peer
            session = synthetic_db.session
            assert session.execute(text("SELECT favorite,hidden,last_read_message_id FROM chat_members WHERE id=1")).one() == (1, 0, 40)
            assert session.execute(text("SELECT favorite,hidden,last_read_message_id FROM chat_members WHERE id=3")).one() == (0, 1, 50)
            assert session.execute(text("SELECT archived FROM chats WHERE id=11")).scalar() == 1
            assert session.execute(text("SELECT count(*) FROM chat_messages")).scalar() == 2

            assigned_again = await svc.assign(1, 10, b, deleted["revision"])
            session.execute(text("DELETE FROM chat_members WHERE id=1"))
            session.execute(text("INSERT INTO chat_members VALUES(5,10,1,'member',0,NULL,0,0,0,NULL,NULL)"))
            session.commit()
            after_rejoin = await svc.get(1)
            assert after_rejoin["assignments"] == []
            assert after_rejoin["revision"] != assigned_again["revision"]
            with pytest.raises(HTTPException) as stale_membership:
                await svc.assign(1, 10, b, assigned_again["revision"])
            assert stale_membership.value.status_code == 409
            await synthetic_db.rollback()
            cleared = await svc.assign(1, 10, None, after_rejoin["revision"])
            assert cleared["revision"] == after_rejoin["revision"]
            with pytest.raises(HTTPException) as inactive:
                await svc.get(3)
            assert inactive.value.status_code == 403
            await synthetic_db.rollback()

    asyncio.run(exercise())


def test_category_cap_and_positions(synthetic_db):
    async def exercise():
        svc = ChatCategoryService(synthetic_db)
        with patch("app.services.chat_category_service.publish", AsyncMock()):
            state = await svc.get(1)
            for i in range(30):
                state = await svc.create(1, f"Category {i}", state["revision"])
            assert len(state["categories"]) == 30
            assert [cat["position"] for cat in state["categories"]] == list(range(30))
            with pytest.raises(HTTPException) as full:
                await svc.create(1, "Overflow", state["revision"])
            assert full.value.status_code == 409
            await synthetic_db.rollback()
            assert await svc.get(1) == state

    asyncio.run(exercise())
