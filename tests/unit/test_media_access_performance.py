"""Offline regression tests for media authorization, timing and schema indexes."""

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from fastapi import HTTPException, Request


class MediaAccessPerformance(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {
            "DATABASE_URL": "postgresql+asyncpg://localhost/unused",
            "JWT_SECRET": "test-only",
            "CRYPTO_KEY": "11" * 32,
            "MEDIA_DIR": str(self.root),
        }))
        from app.core.config import settings

        self.enterContext(patch.object(settings, "MEDIA_DIR", str(self.root)))
        self.request = Request({"type": "http", "path": "/media/test.jpg", "headers": []})
        self.db = AsyncMock()
        self.user = SimpleNamespace(id=1,is_active=True,is_bot=False,factor_session_epoch=0)

    async def test_authorized_media_releases_db_and_reports_timing(self):
        from app.routers.media import download_media

        (self.root / "test.jpg").write_bytes(b"test-only")
        self.db.execute.return_value = Mock()
        self.db.execute.return_value.first.return_value = ("/media/test.jpg", None, None, 1)
        self.request.state.auth_session_ms = 12.5
        self.request.state.auth_user_ms = 14.5
        response = await download_media("test.jpg", self.request, self.user, self.db)
        self.db.rollback.assert_awaited_once()
        self.assertEqual(response.headers["cache-control"], "private, no-store")
        self.assertIn("session;dur=12.50", response.headers["server-timing"])
        self.assertIn("user;dur=14.50", response.headers["server-timing"])
        self.assertTrue(response.headers["server-timing"].count(";dur=") == 4)
        self.assertEqual(int(response.headers["content-length"]), 9)

    async def test_denied_media_still_releases_db(self):
        from app.routers.media import download_media

        (self.root / "test.jpg").write_bytes(b"test-only")
        self.db.execute.return_value = Mock()
        self.db.execute.return_value.first.return_value = None
        with self.assertRaises(HTTPException) as error:
            await download_media("test.jpg", self.request, self.user, self.db)
        self.assertEqual(error.exception.status_code, 404)
        self.db.rollback.assert_awaited_once()

    async def test_media_rejects_traversal_before_lookup(self):
        from app.routers.media import download_media

        with self.assertRaises(HTTPException) as error:
            await download_media("../private.jpg", self.request, self.user, self.db)
        self.assertEqual(error.exception.status_code, 404)
        self.db.execute.assert_not_awaited()

    async def test_symlink_loop_rejected_without_db_query(self):
        from app.routers.media import download_media
        loop = self.root / "loop.jpg"
        loop.symlink_to(loop)
        with self.assertRaises(HTTPException) as error:
            await download_media("loop.jpg", self.request, self.user, self.db)
        self.assertEqual(error.exception.status_code, 404)
        self.db.execute.assert_not_awaited()

    async def test_blob_is_resolved_only_after_logical_acl(self):
        from app.services.media_access_service import MediaAccessService

        physical = self.root / "blobs" / "test.bin"
        physical.parent.mkdir()
        physical.write_bytes(b"sample")
        self.db.execute.return_value = Mock()
        self.db.execute.return_value.first.return_value = ("/media/blobs/test.bin", "first.txt", 42, 1)
        service = MediaAccessService(self.db)
        authorized = await service.authorize("logical.bin", self.user.id)
        self.assertEqual(authorized.target, physical)
        self.assertEqual(authorized.filename, "first.txt")
        self.assertEqual((authorized.blob_id, authorized.uploader_id), (42, 1))
        self.db.execute.return_value.first.return_value = ("/media/blobs/test.bin", "second.txt", 42, 1)
        authorized = await service.authorize("other.bin", self.user.id)
        self.assertEqual(authorized.filename, "second.txt")
        self.assertEqual((authorized.blob_id, authorized.uploader_id), (42, 1))
        self.db.execute.reset_mock()
        with self.assertRaises(HTTPException) as error:
            await service.authorize("blobs/test.bin", self.user.id)
        self.assertEqual(error.exception.status_code, 404)
        self.db.execute.assert_not_awaited()

    async def test_auth_records_measurements_without_exposing_credentials(self):
        from app.core.deps import get_current_user

        with (
            patch("app.core.deps.decode_access_token_with_epoch", return_value=(1, "sid", 0)),
            patch("app.core.deps.session_active", AsyncMock(return_value=True)),
            patch("app.core.deps.get_redis"),
            patch("app.core.deps.UserRepository") as repository,
        ):
            repository.return_value.get_by_id = AsyncMock(return_value=self.user)
            result = await get_current_user(self.request, SimpleNamespace(credentials="dummy"), self.db)
        self.assertIs(result, self.user)
        self.assertGreaterEqual(self.request.state.auth_session_ms, 0)
        self.assertGreaterEqual(self.request.state.auth_user_ms, 0)

    def test_bootstrap_schema_and_migration_have_matching_indexes(self):
        from alembic.config import Config
        from alembic.script import ScriptDirectory
        from app.models import Base
        from app.scripts.bootstrap_db import REVISION

        scripts = ScriptDirectory.from_config(Config("alembic.ini"))
        self.assertEqual(scripts.get_current_head(), REVISION)
        migration = scripts.get_revision("15_media_access_indexes")
        self.assertEqual(migration.down_revision, "14_read_positions")
        for name, table, column in migration.module.INDEXES:
            self.assertTrue(any(index.name == name and [c.name for c in index.columns] == [column]
                                for index in Base.metadata.tables[table].indexes), name)
