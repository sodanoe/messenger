"""Small pre-parser request guard for only the new TOTP credential exchanges."""
from fastapi import HTTPException, Request
from fastapi.routing import APIRoute

from app.core.rate_limit import rate_limit
from app.core.redis_client import get_redis

# The route object is copied into legacy and v1; its path remains relative
# to the auth router. Both surfaces share rate-limit keys.
EXCHANGE_PATHS = {
    "/auth/login/totp": "attempt",
    "/auth/login/totp/cancel": "cancel",
    "/auth/totp/recovery/confirm": "confirm",
    "/auth/totp/setup": "setup",
    "/auth/totp/confirm": "confirm",
    "/auth/totp/disable": "disable",
    "/auth/totp/cancel": "cancel",
    "/auth/totp/recovery/cancel": "cancel",
}
MAX_BODY = 4096


class TotpExchangeRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()
        kind = EXCHANGE_PATHS.get(self.path)
        if kind is None or self.methods != {"POST"}:
            return handler

        async def guarded(request: Request):
            ip = request.client.host if request.client else "unknown"
            await rate_limit(get_redis(), f"totp:{kind}:ip:{ip}", 60)
            length = request.headers.get("content-length")
            if length is not None and (not length.isascii() or not length.isdecimal() or len(length) > 10):
                raise HTTPException(400, "Invalid content length")
            if length is not None and int(length) > MAX_BODY:
                raise HTTPException(413, "Request body too large")
            body = bytearray()
            async for chunk in request.stream():
                if len(body) + len(chunk) > MAX_BODY:
                    raise HTTPException(413, "Request body too large")
                body.extend(chunk)
            # Replay only the bounded bytes to FastAPI's normal validator.
            # Do not set private Request internals or bypass validation.
            delivered = False

            async def receive():
                nonlocal delivered
                if delivered:
                    return await request.receive()
                delivered = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}

            return await handler(Request(request.scope, receive=receive))

        return guarded
