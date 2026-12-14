"""SEC-08 / SEC-18 browser security headers and HTTPS enforcement for the API."""
from __future__ import annotations

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from ..config import get_settings

API_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        s = get_settings()
        if s.https_only:
            proto = request.headers.get("x-forwarded-proto", request.url.scheme)
            if proto != "https" and not request.url.path.startswith("/health"):
                return JSONResponse({"error": {"code": "https_required"}}, status_code=400)
        response = await call_next(request)
        h = response.headers
        h.setdefault("Content-Security-Policy", API_CSP)
        h["X-Content-Type-Options"] = "nosniff"
        h["X-Frame-Options"] = "DENY"
        h["Referrer-Policy"] = "strict-origin-when-cross-origin"
        h["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        h["Cross-Origin-Opener-Policy"] = "same-origin"
        h["Cross-Origin-Resource-Policy"] = "same-site"
        h.setdefault("Cache-Control", "no-store")
        if s.https_only:
            h["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return response
