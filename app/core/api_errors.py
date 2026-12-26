"""Stable HTTP error envelope for public API v1; legacy API is untouched."""

from enum import StrEnum
from http import HTTPStatus
import logging

from asyncpg.exceptions import PostgresConnectionError
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel
from redis.exceptions import ConnectionError as RedisConnectionError, TimeoutError as RedisTimeoutError
from sqlalchemy.exc import DBAPIError, DisconnectionError, TimeoutError as PoolTimeoutError
from starlette.exceptions import HTTPException


logger = logging.getLogger(__name__)


class ErrorCode(StrEnum):
    BAD_REQUEST = "bad_request"
    UNAUTHENTICATED = "unauthenticated"
    FORBIDDEN = "forbidden"
    NOT_FOUND = "not_found"
    METHOD_NOT_ALLOWED = "method_not_allowed"
    CONFLICT = "conflict"
    GONE = "gone"
    PAYLOAD_TOO_LARGE = "payload_too_large"
    UNSUPPORTED_MEDIA_TYPE = "unsupported_media_type"
    VALIDATION_ERROR = "validation_error"
    RATE_LIMITED = "rate_limited"
    INTERNAL_ERROR = "internal_error"
    SERVICE_UNAVAILABLE = "service_unavailable"
    INSUFFICIENT_STORAGE = "insufficient_storage"
    HTTP_ERROR = "http_error"


CODES = {
    400: ErrorCode.BAD_REQUEST,
    401: ErrorCode.UNAUTHENTICATED,
    403: ErrorCode.FORBIDDEN,
    404: ErrorCode.NOT_FOUND,
    405: ErrorCode.METHOD_NOT_ALLOWED,
    409: ErrorCode.CONFLICT,
    410: ErrorCode.GONE,
    413: ErrorCode.PAYLOAD_TOO_LARGE,
    415: ErrorCode.UNSUPPORTED_MEDIA_TYPE,
    422: ErrorCode.VALIDATION_ERROR,
    429: ErrorCode.RATE_LIMITED,
    500: ErrorCode.INTERNAL_ERROR,
    503: ErrorCode.SERVICE_UNAVAILABLE,
    507: ErrorCode.INSUFFICIENT_STORAGE,
}


class FieldIssue(BaseModel):
    loc: list[str | int]
    msg: str
    type: str


class ErrorInfo(BaseModel):
    code: ErrorCode
    message: str


class ApiErrorResponse(BaseModel):
    error: ErrorInfo
    # The existing React client reads detail; keep this field compatible.
    detail: str | list[FieldIssue]


ERROR_RESPONSES = {
    "default": {
        "model": ApiErrorResponse,
        "description": "HTTP error: stable error.code, human-readable message and compatible detail.",
    },
    422: {
        "model": ApiErrorResponse,
        "description": "Request validation failed (field errors omit raw input).",
    },
}


def _status_message(status_code: int) -> str:
    try:
        return HTTPStatus(status_code).phrase
    except ValueError:
        return "Request failed"


def _response(status_code: int, detail: str | list[FieldIssue], headers=None):
    if status_code < 200 or status_code in (204, 304):
        return Response(status_code=status_code, headers=headers)
    code = CODES.get(status_code, ErrorCode.HTTP_ERROR)
    message = detail if isinstance(detail, str) else "Request validation failed"
    body = ApiErrorResponse(error=ErrorInfo(code=code, message=message), detail=detail)
    return JSONResponse(status_code=status_code, content=body.model_dump(mode="json"), headers=headers)


async def http_error(_request: Request, exc: HTTPException) -> Response:
    # Unexpected internal detail must never reach an API consumer. Explicit
    # operational messages such as a full media quota remain actionable.
    detail = exc.detail if isinstance(exc.detail, str) else _status_message(exc.status_code)
    if exc.status_code >= 500 and exc.status_code not in (503, 507):
        detail = _status_message(exc.status_code)
    return _response(exc.status_code, detail, exc.headers)


async def validation_error(_request: Request, exc: RequestValidationError) -> Response:
    errors = []
    for issue in exc.errors():
        kind = str(issue.get("type", "validation_error"))
        # Do not echo input, ctx or custom validator exceptions (passwords,
        # invite codes and other request values may be present there).
        message = "Invalid value" if kind in ("value_error", "assertion_error") else str(issue.get("msg", "Invalid value"))
        errors.append(FieldIssue(loc=list(issue.get("loc", ())), msg=message, type=kind))
    return _response(422, errors)


async def legacy_validation_error(_request: Request, exc: RequestValidationError) -> Response:
    # Preserve the old error shape and validator text, never echo raw inputs
    # or exception context (e.g. passwords/keys in JSON request bodies).
    errors = [
        {"loc": list(issue.get("loc", ())), "msg": str(issue.get("msg", "Invalid value")),
         "type": str(issue.get("type", "validation_error"))}
        for issue in exc.errors()
    ]
    return JSONResponse(status_code=422, content={"detail":errors})


async def internal_error(_request: Request, _exc: Exception) -> Response:
    # Starlette's server error middleware continues to log the exception.
    return _response(500, "Internal Server Error")


DEPENDENCY_ERRORS = (RedisConnectionError, RedisTimeoutError, PostgresConnectionError,
                     PoolTimeoutError, DisconnectionError, ConnectionError, DBAPIError)


def dependency_unavailable(exc: Exception) -> bool:
    # SQL syntax/constraint errors are real defects, not availability errors.
    # A connection-lost DBAPI error may wrap asyncpg or OS transport failures.
    current = exc
    for _ in range(6):
        if isinstance(current, DBAPIError) and current.connection_invalidated:
            return True
        if isinstance(current, (RedisConnectionError, RedisTimeoutError, PostgresConnectionError,
                                PoolTimeoutError, DisconnectionError, ConnectionError)):
            return True
        current = getattr(current, "orig", None) or current.__cause__
        if current is None:
            return False
    return False


async def dependency_error(_request: Request, exc: Exception) -> Response:
    if not dependency_unavailable(exc):
        raise exc
    logger.warning("API dependency unavailable: %s", type(exc).__name__)
    return _response(503, "Service temporarily unavailable")


async def legacy_dependency_error(_request: Request, exc: Exception) -> Response:
    if not dependency_unavailable(exc):
        raise exc
    logger.warning("API dependency unavailable: %s", type(exc).__name__)
    return JSONResponse(status_code=503, content={"detail":"Service temporarily unavailable"})


def install_dependency_error_handlers(app: FastAPI, *, legacy: bool = False) -> None:
    for error in DEPENDENCY_ERRORS:
        app.add_exception_handler(error, legacy_dependency_error if legacy else dependency_error)


def install_v1_error_handlers(app: FastAPI) -> None:
    install_dependency_error_handlers(app)
    app.add_exception_handler(HTTPException, http_error)
    app.add_exception_handler(RequestValidationError, validation_error)
    app.add_exception_handler(Exception, internal_error)
