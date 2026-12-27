"""Offline checks: no database, network, Docker or real media directory."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError


class RuntimeGuards(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "DATABASE_URL": "postgresql+asyncpg://localhost/unused",
                    "JWT_SECRET": "test-only",
                    "CRYPTO_KEY": "11" * 32,
                    "MEDIA_DIR": str(self.root),
                },
            )
        )
        from app.core.config import settings

        self.enterContext(
            patch.multiple(
                settings,
                MEDIA_DIR=str(self.root),
                MEDIA_MIN_FREE_MB=0,
                MEDIA_STORAGE_LIMIT_MB=2,
                MEDIA_USER_LIMIT_MB=1,
            )
        )
        self.db = AsyncMock()

    async def test_candidate_preflight_failure(self):
        from app.scripts import check_ready

        with (
            patch.object(
                check_ready, "check_dependencies", side_effect=RuntimeError("offline")
            ),
            patch.object(check_ready, "close_redis") as close,
            patch.object(check_ready, "engine", AsyncMock()) as engine,
        ):
            with self.assertRaises(RuntimeError):
                await check_ready.main()
            close.assert_awaited_once()
            engine.dispose.assert_awaited_once()

    async def test_key_guard(self):
        from app.routers.health import check_key
        from app.crypto.service import encrypt_text, async_decrypt_safe

        self.db.scalar.return_value = None
        await check_key(self.db, allow_empty_schema=True)
        self.db.scalars.assert_not_awaited()
        self.db.scalars.return_value = ["bad", encrypt_text("test")]
        await check_key(self.db)
        self.db.scalars.return_value = ["bad"]
        with self.assertRaises(RuntimeError):
            await check_key(self.db)
        with self.assertLogs("app.crypto.service", "ERROR"):
            self.assertEqual(await async_decrypt_safe("bad"), "[Сообщение недоступно]")
        # An empty message history can still contain an encrypted HMAC key.
        self.db.scalars.return_value = []
        self.db.scalar.side_effect = ["outgoing_webhooks", encrypt_text("signing-secret")]
        await check_key(self.db)
        self.db.scalar.side_effect = ["outgoing_webhooks", "bad"]
        with self.assertRaises(RuntimeError):
            await check_key(self.db)

    async def test_health(self):
        from app.routers import health

        self.enterContext(
            patch("app.services.emoji_service.EMOJI_DIR", str(self.root / "emojis"))
        )
        from app.main import app

        async def request(path):
            send = AsyncMock()
            await app(
                {
                    "type": "http",
                    "method": "GET",
                    "path": path,
                    "query_string": b"",
                    "headers": [],
                    "http_version": "1.1",
                    "scheme": "http",
                },
                AsyncMock(),
                send,
            )
            return send.await_args_list[0].args[0]["status"], send.await_args_list[
                1
            ].args[0]["body"]

        with (
            patch.object(health, "AsyncSessionLocal") as session,
            patch.object(health, "get_redis") as redis,
        ):
            session.return_value.__aenter__.return_value = self.db
            self.db.scalar.side_effect = [health.REVISION, 1, "outgoing_webhooks", None]
            self.db.scalars.return_value = []
            self.db.execute.return_value = Mock(all=Mock(return_value=[]))
            redis.return_value.ping = AsyncMock(return_value=True)
            self.assertEqual(
                await request("/health/ready"), (200, b'{"status":"ready"}')
            )
            self.db.scalar.side_effect = ["old"]
            self.assertEqual((await request("/health/ready"))[0], 503)
            # Revision alone does not prove that the correct database is initialized.
            self.db.scalar.side_effect = [health.REVISION, None]
            status, body = await request("/health/ready")
            self.assertEqual(status, 503)
            self.assertNotIn(b"owner", body)
            self.assertEqual((await request("/health/live"))[0], 200)
            self.db.scalar.side_effect = [health.REVISION, 1, "outgoing_webhooks", None]
            redis.return_value.ping.side_effect = RuntimeError("sensitive")
            status, body = await request("/health/ready")
            self.assertEqual(status, 503)
            self.assertNotIn(b"sensitive", body)
            self.assertEqual((await request("/health/live"))[0], 200)

    async def test_upload(self):
        from app.services.media_service import MediaService

        service = MediaService(self.db)
        service.repo = AsyncMock()
        service.blobs = AsyncMock()
        service.blobs.find.return_value = None
        service.blobs.lock_active_owner.return_value = True
        service.blobs.create.side_effect = lambda **fields: SimpleNamespace(id=1, **fields)
        self.enterContext(patch("app.services.media_service.read_image", AsyncMock(return_value=(b"abc", "image/png"))))
        self.enterContext(patch("app.services.media_service.max_upload_mb", AsyncMock(return_value=20)))
        service._get_settings_bulk = AsyncMock(
            return_value=dict(max_size=80, colors=8, quality=70)
        )
        self.enterContext(patch("app.services.media_service.process_image_sync", Mock(return_value=(b"abc", ".png"))))
        upload = SimpleNamespace(filename="image.png")
        for sizes, code in [([2**21], 507), ([0, 2**20], 413)]:
            service.repo.get_total_size.side_effect = sizes
            with self.assertRaises(HTTPException) as error:
                await service.upload(1, upload)
            self.assertEqual(error.exception.status_code, code)
        service.repo.create.assert_not_awaited()
        self.assertIn("pg_advisory_xact_lock", str(self.db.execute.await_args.args[0]))
        service.repo.get_total_size.side_effect = [0, 0]
        service.repo.create.side_effect = RuntimeError("flush failed")
        with self.assertRaises(RuntimeError):
            await service.upload(1, upload)
        self.assertFalse(list(self.root.rglob("*.png")))
        service.repo.create.side_effect = None
        service.repo.get_total_size.side_effect = [2**21 - 3, 2**20 - 3]
        await service.upload(1, upload)
        self.assertEqual(next(self.root.rglob("*.png")).read_bytes(), b"abc")
        self.db.commit.assert_awaited_once()

    async def test_known_image_reuse_checks_logical_quota_without_reencoding(self):
        from app.services.media_service import MediaService

        service = MediaService(self.db)
        service.repo = AsyncMock()
        service.blobs = AsyncMock()
        original = self.root / "blobs" / "test.jpg"
        original.parent.mkdir()
        original.write_bytes(b"compressed")
        blob = SimpleNamespace(id=3, path="/media/blobs/test.jpg", size=10, raw_size=3)
        service.blobs.find.return_value = blob
        service.blobs.lock_active_owner.return_value = True
        service.repo.get_total_size.return_value = 0
        service.repo.create.side_effect = lambda **fields: SimpleNamespace(id=17, **fields)
        service._get_settings_bulk = AsyncMock(return_value=dict(max_size=80, quality=70))
        with (
            patch("app.services.media_service.read_image", AsyncMock(return_value=(b"abc", "image/jpeg"))),
            patch("app.services.media_service.max_upload_mb", AsyncMock(return_value=20)),
            patch("app.services.media_service.process_image_sync") as process,
            patch("app.services.media_service.check_disk_space") as disk,
        ):
            result = await service.upload(1, SimpleNamespace(filename="new.jpg"))
            self.assertEqual(result["id"], 17)
            self.assertNotIn("/blobs/", result["url"])
            self.assertEqual(result["original_name"], "new.jpg")
            self.assertEqual(result["size"], 10)
            service.repo.get_total_size.assert_awaited_once_with(1)
            service.blobs.create.assert_not_awaited()
            process.assert_not_called()
            disk.assert_not_called()
            self.assertEqual(original.read_bytes(), b"compressed")
            self.db.commit.assert_awaited_once()
            service.repo.get_total_size.return_value = 2**20
            with self.assertRaises(HTTPException) as error:
                await service.upload(1, SimpleNamespace(filename="quota.jpg"))
            self.assertEqual(error.exception.status_code, 413)
            original.unlink()
            with self.assertRaises(HTTPException) as error:
                await service.upload(1, SimpleNamespace(filename="missing.jpg"))
            self.assertEqual(error.exception.status_code, 503)
            process.assert_not_called()
            self.assertEqual(service.repo.create.await_count, 1)

    async def test_cleanup_only_expires_old_files(self):
        from app.services.media_service import MediaService

        service = MediaService(self.db)
        service.repo = AsyncMock()
        self.db.scalar.return_value = True
        service.repo.prune_expired.return_value = []
        service.repo.get_total_size.return_value = 3 * 1024**2
        self.assertEqual(await service.cleanup_old_files(), 0)
        service.repo.prune_expired.assert_awaited_once()
        live_cutoff, abandoned_cutoff = service.repo.prune_expired.await_args.args
        self.assertLess(live_cutoff, abandoned_cutoff)
        service.repo.get_total_size.assert_not_awaited()

    async def test_files(self):
        from app.services.file_cleanup import reserve_upload, commit_upload

        with patch(
            "app.services.file_cleanup.shutil.disk_usage",
            return_value=SimpleNamespace(free=1),
        ):
            with self.assertRaises(HTTPException):
                await reserve_upload(self.db, self.root, 2)
        path = self.root / "sample"
        with patch("app.services.file_cleanup.os.fsync", side_effect=OSError):
            with self.assertRaises(OSError):
                await commit_upload(self.db, path, b"x")
        self.assertFalse(path.exists())
        self.db.commit.side_effect = IntegrityError("", {}, Exception())
        with self.assertRaises(IntegrityError):
            await commit_upload(self.db, path, b"x")
        self.assertFalse(path.exists())
        self.db.commit.side_effect = ConnectionError()
        with (
            self.assertLogs("app.services.file_cleanup", "ERROR"),
            self.assertRaises(ConnectionError),
        ):
            await commit_upload(self.db, path, b"x")
        with self.assertRaises(FileExistsError):
            await commit_upload(self.db, path, b"y")
        self.assertEqual(path.read_bytes(), b"x")

    async def test_redis_recovery(self):
        from app.ws.pubsub import publish_to_many

        with (
            patch("app.core.redis_client.get_redis") as get,
            self.assertLogs("app.ws.pubsub", "ERROR"),
        ):
            redis = get.return_value
            redis.pipeline.return_value.execute = AsyncMock(
                side_effect=ConnectionError()
            )
            redis.publish = AsyncMock(side_effect=[ConnectionError(), 1])
            await publish_to_many(
                [1, 2], dict(type="new_message", sender_id=1, id=3, content="private")
            )
            self.assertEqual(redis.publish.await_count, 2)
            self.assertEqual(
                json.loads(redis.publish.await_args.args[1]),
                [[1, 2], {"type": "resync_required"}],
            )

    def test_locked_runtime(self):
        from importlib.metadata import version

        for line in Path("requirements.lock").read_text().splitlines():
            if not line or line.startswith("#"):
                continue
            name, expected = line.split("==")
            with self.subTest(package=name):
                self.assertEqual(version(name), expected)

    def test_webhook_gate(self):
        for response, expected in [
            ('{"status":"ready"}200', 0),
            ("index.html200", 1),
            ("error503", 1),
        ]:
            script = 'curl() { printf "%s" "$REPLY"; }; sleep() { :; }; source deploy/check-ready.sh'
            result = subprocess.run(
                ["bash", "-c", script],
                env={"REPLY": response, "READY_ATTEMPTS": "1"},
                capture_output=True,
            )
            self.assertEqual(result.returncode, expected, result.stderr)
