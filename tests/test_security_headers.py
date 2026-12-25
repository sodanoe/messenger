"""Public sticker extension allowlist and no-store security headers."""
import tempfile
import unittest
from pathlib import Path

from starlette.exceptions import HTTPException
from app.core.public_stickers import PublicStickers
from app.core.security_headers import SecurityHeadersMiddleware


class SecurityHeaders(unittest.IsolatedAsyncioTestCase):
    async def test_sticker_only_raster(self):
        with tempfile.TemporaryDirectory() as root:
            Path(root, "bad.svg").write_bytes(b"<svg/>")
            Path(root, "ok.png").write_bytes(b"test")
            static = PublicStickers(directory=root)
            scope = {"type":"http","method":"GET","headers":[]}
            with self.assertRaises(HTTPException) as error:
                await static.get_response("bad.svg",scope)
            self.assertEqual(error.exception.status_code,404)
            response = await static.get_response("ok.png",scope)
            self.assertEqual(response.headers["x-content-type-options"],"nosniff")

    async def test_authenticated_response_not_cached(self):
        events = []

        async def dest(event):
            events.append(event)

        async def app(scope, receive, send):
            await send({"type":"http.response.start","status":200,"headers":[]})
            await send({"type":"http.response.body","body":b"ok"})

        await SecurityHeadersMiddleware(app)({
            "type":"http","path":"/api/v1/chats/","headers":[(b"authorization", b"Bearer test")]
        }, None, dest)
        headers = dict(events[0]["headers"])
        self.assertEqual(headers[b"cache-control"],b"private, no-store")
        self.assertEqual(headers[b"x-content-type-options"],b"nosniff")
        self.assertEqual(headers[b"x-frame-options"],b"DENY")
        self.assertEqual(events[1]["body"],b"ok")
