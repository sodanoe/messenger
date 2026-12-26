"""Offline unit checks for portable backup payload validation."""

import io
import tarfile
import tempfile
import unittest
from pathlib import Path

from app.scripts.selfhost_state import media_state, safe_member, validate_state


class SelfhostState(unittest.TestCase):
    def test_roundtrip_media(self):
        with tempfile.TemporaryDirectory() as source, tempfile.TemporaryDirectory() as destination:
            root = Path(source)
            (root / "avatars").mkdir()
            (root / "avatars" / "file.jpg").write_bytes(b"private-test-content")
            buffer = io.BytesIO()
            media_state(root, False, buffer)
            buffer.seek(0)
            media_state(Path(destination), True, buffer)
            restored = Path(destination) / "avatars" / "file.jpg"
            self.assertEqual(restored.read_bytes(), b"private-test-content")
            self.assertEqual(restored.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(RuntimeError):
                media_state(Path(destination), True, buffer)

    def test_reject_links_and_traversal(self):
        for path, kind in (("../secret", tarfile.REGTYPE), ("/absolute", tarfile.REGTYPE),
                           ("link", tarfile.SYMTYPE), ("hardlink", tarfile.LNKTYPE)):
            with self.subTest(path=path):
                member = tarfile.TarInfo(path)
                member.type = kind
                with self.assertRaises(ValueError):
                    safe_member(member)

    def test_never_restore_sessions_or_tickets(self):
        state = {"profile:status:12": "test", "admin:media:quality": "60", "chat:reads:1": {"start": "0", "12": "10"}}
        self.assertEqual(validate_state(state), state)
        self.assertEqual(validate_state({**state, "admin:media:max_upload_mb":"1"})["admin:media:max_upload_mb"], "1")
        for value in ("0", "-1", "abc", "1000000000"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_state({**state, "admin:media:max_upload_mb":value})
        for key in ("refresh:12:test", "session:version:12", "ws:ticket:test", "ws:pending:12", "login:attempts:127.0.0.1"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_state({**state, key: "test"})
