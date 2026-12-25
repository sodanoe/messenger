"""Small ASGI middleware; no buffering or extra work per streamed chunk."""
from starlette.datastructures import Headers, MutableHeaders


class SecurityHeadersMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        request_headers = Headers(scope=scope)
        path = scope.get("path", "")
        private = "authorization" in request_headers or path.startswith(("/auth/", "/api/v1/auth/"))

        async def secured_send(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.setdefault("X-Content-Type-Options", "nosniff")
                headers.setdefault("X-Frame-Options", "DENY")
                headers.setdefault("Referrer-Policy", "no-referrer")
                if private:
                    headers["Cache-Control"] = "private, no-store"
            await send(message)

        return await self.app(scope, receive, secured_send)
