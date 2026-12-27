"""Bound the rich JSON body before the framework's ordinary request parser."""
from fastapi import HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute

from app.schemas.rich import MAX_RAW_HTTP_BYTES, RichJSONError, RichJSONTooLarge, strict_rich_json


class RichWriteRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()
        if not self.methods.intersection({"POST", "PUT"}):
            return handler

        async def guarded(request: Request):
            content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
            encoding = request.headers.get("content-encoding", "identity").strip().lower()
            if content_type != "application/json" or encoding != "identity":
                raise HTTPException(415, "Rich messages require uncompressed UTF-8 JSON")
            length = request.headers.get("content-length")
            if length is not None and (not length.isascii() or not length.isdecimal() or len(length) > 10):
                raise HTTPException(400, "Invalid content length")
            if length is not None and int(length) > MAX_RAW_HTTP_BYTES:
                raise HTTPException(413, "Request body too large")
            body = bytearray()
            async for chunk in request.stream():
                if len(body) + len(chunk) > MAX_RAW_HTTP_BYTES:
                    raise HTTPException(413, "Request body too large")
                body.extend(chunk)
            bounded = bytes(body)
            try:
                strict_rich_json(bounded)
            except RichJSONTooLarge:
                raise HTTPException(413, "Request body too large") from None
            except RichJSONError:
                raise HTTPException(422, "Invalid rich JSON") from None
            # FastAPI resolves the usual auth/rate dependencies, generates
            # OpenAPI, and validates the bounded replay normally.
            delivered = False

            async def receive():
                nonlocal delivered
                if delivered:
                    return await request.receive()
                delivered = True
                return {"type": "http.request", "body": bounded, "more_body": False}

            try:
                return await handler(Request(request.scope, receive=receive))
            except RequestValidationError:
                # Validation metadata can contain arbitrary object keys or bad
                # discriminators; never reflect those values into error JSON.
                raise HTTPException(422, "Invalid rich message request") from None

        return guarded
