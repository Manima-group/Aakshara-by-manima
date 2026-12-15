"""SEC-10 safe errors: stable codes, request IDs, no stack traces or DB errors to clients."""
from __future__ import annotations

import logging
import uuid

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.exc import TimeoutError as SATimeoutError
from starlette.middleware.base import BaseHTTPMiddleware

from ..security.ratelimit import RateLimited

log = logging.getLogger("aakshara")


class AppError(Exception):
    status = 400
    code = "bad_request"

    def __init__(self, message: str = "", *, code: str | None = None, status: int | None = None, details=None):
        super().__init__(message or self.code)
        self.message = message or (code or self.code).replace("_", " ")
        if code:
            self.code = code
        if status:
            self.status = status
        self.details = details


class NotFound(AppError):
    status, code = 404, "not_found"


class Forbidden(AppError):
    status, code = 403, "forbidden"


class Unauthenticated(AppError):
    status, code = 401, "unauthenticated"


class Conflict(AppError):
    status, code = 409, "conflict"


class Unprocessable(AppError):
    status, code = 422, "validation_failed"


class ProviderUnavailable(AppError):
    status, code = 503, "provider_unavailable"


class FeatureDenied(AppError):
    status, code = 403, "feature_not_enabled"


class RequestIdMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        incoming = request.headers.get("x-request-id", "")
        rid = incoming if incoming.isascii() and 8 <= len(incoming) <= 64 and incoming.replace("-", "").isalnum() else uuid.uuid4().hex
        request.state.request_id = rid
        response = await call_next(request)
        response.headers["X-Request-ID"] = rid
        return response


def _rid(request: Request) -> str:
    return getattr(request.state, "request_id", "unknown")


def _body(request: Request, code: str, message: str, details=None) -> dict:
    out = {"error": {"code": code, "message": message, "request_id": _rid(request)}}
    if details:
        out["error"]["details"] = details
    return out


def install(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(request: Request, exc: AppError):
        return JSONResponse(_body(request, exc.code, exc.message, exc.details), status_code=exc.status)

    @app.exception_handler(HTTPException)
    async def _http(request: Request, exc: HTTPException):
        code = {401: "unauthenticated", 403: "forbidden", 404: "not_found", 405: "method_not_allowed"}.get(
            exc.status_code, "error"
        )
        return JSONResponse(_body(request, code, str(exc.detail) if exc.status_code < 500 else "error"),
                            status_code=exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError):
        details = [
            {"field": ".".join(str(p) for p in e.get("loc", ()) if p != "body"), "issue": e.get("type"),
             "message": e.get("msg")}
            for e in exc.errors()
        ]
        return JSONResponse(_body(request, "validation_failed", "Request validation failed", details), status_code=422)

    @app.exception_handler(RateLimited)
    async def _rl(request: Request, exc: RateLimited):
        return JSONResponse(_body(request, "rate_limited", "Too many requests, try again later"), status_code=429,
                            headers={"Retry-After": str(exc.limit.window_s)})

    @app.exception_handler(IntegrityError)
    async def _integrity(request: Request, exc: IntegrityError):
        log.warning("integrity_error request_id=%s constraint=%s", _rid(request),
                    getattr(getattr(exc.orig, "diag", None), "constraint_name", None))
        state = getattr(exc.orig, "sqlstate", None)
        if state in ("23514", "23502", "23503"):  # check / not-null / foreign key: the input is invalid, not a duplicate
            return JSONResponse(_body(request, "invalid_reference", "Some required details are missing or invalid"),
                                status_code=422)
        return JSONResponse(_body(request, "conflict", "The request conflicts with existing data"), status_code=409)

    @app.exception_handler(OperationalError)
    async def _op(request: Request, exc: OperationalError):
        log.error("db_operational_error request_id=%s", _rid(request))
        return JSONResponse(_body(request, "service_unavailable", "Temporarily unavailable"), status_code=503)

    @app.exception_handler(SATimeoutError)
    async def _pool_busy(request: Request, exc: SATimeoutError):
        log.warning("db_pool_exhausted request_id=%s", _rid(request))
        return JSONResponse(_body(request, "service_busy", "The service is busy, please retry shortly"), status_code=503,
                            headers={"Retry-After": "2"})

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception):
        log.exception("unhandled_error request_id=%s", _rid(request))
        return JSONResponse(_body(request, "internal_error", "An internal error occurred"), status_code=500)
