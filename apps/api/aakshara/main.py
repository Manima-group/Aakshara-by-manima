"""Aakshara by Manima API application factory."""
from __future__ import annotations

import importlib
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware

from .config import get_settings
from .core import errors
from .core.access import route_policy
from .security.headers import SecurityHeadersMiddleware


def discover_router_modules() -> list[str]:
    """Every aakshara/modules/<name>/routes*.py exposing `router` is mounted (sorted, deterministic)."""
    import pkgutil
    from pathlib import Path

    base = Path(__file__).parent / "modules"
    out = []
    for pkg in sorted(p.name for p in base.iterdir() if p.is_dir() and (p / "__init__.py").exists()):
        for m in sorted(pkgutil.iter_modules([str(base / pkg)]), key=lambda x: x.name):
            if m.name == "routes" or m.name.startswith("routes_"):
                out.append(f"aakshara.modules.{pkg}.{m.name}")
    return out


ROUTER_MODULES = discover_router_modules()


def iter_routes(routes):
    """Flatten routes, descending into included routers (FastAPI wraps them in _IncludedRouter)."""
    for r in routes:
        inner = getattr(r, "original_router", None)
        if inner is not None:
            yield from iter_routes(inner.routes)
        else:
            yield r


def assert_route_policies(app: FastAPI) -> list[str]:
    missing = []
    for r in iter_routes(app.routes):
        path = getattr(r, "path", "")
        if path in ("/openapi.json",) or path.startswith(("/docs", "/redoc")):
            continue
        if not hasattr(r, "dependant"):
            continue
        if route_policy(r) is None:
            missing.append(f"{sorted(getattr(r, 'methods', []))} {path}")
    return missing


def load_handlers() -> None:
    """Import outbox handlers and obligation probes (API process and Celery worker both need them)."""
    for modname in ROUTER_MODULES:
        importlib.import_module(modname)  # some modules register handlers next to their routes
    importlib.import_module("aakshara.workers.handlers")
    for modname in [m.rsplit(".", 1)[0] + ".handlers" for m in ROUTER_MODULES]:
        try:
            importlib.import_module(modname)  # optional per-module outbox handlers / obligation probes
        except ModuleNotFoundError as exc:
            if exc.name != modname:
                raise


def create_app() -> FastAPI:
    s = get_settings()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    app = FastAPI(
        title="Aakshara by Manima API",
        version="0.1.0",
        description="Multi-tenant API for Aakshara Pathashala (schools) and Aakshara Kalashala (colleges).",
        debug=False,  # SEC-10: never enable debug in any environment
        docs_url=None if s.is_production_like else "/docs",
        redoc_url=None,
        openapi_url=None if s.env == "production" else "/openapi.json",
    )
    errors.install(app)
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(
        CORSMiddleware,  # SEC-07: explicit origins only, credentials only for approved origins
        allow_origins=[o for o in s.cors_origins if o != "*"],
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "X-CSRF-Token", "Idempotency-Key", "If-Match", "X-Request-ID", "Authorization"],
        expose_headers=["X-Request-ID"],
        max_age=600,
    )
    if s.trusted_hosts != ["*"]:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=s.trusted_hosts)
    app.add_middleware(errors.RequestIdMiddleware)

    for modname in ROUTER_MODULES:
        mod = importlib.import_module(modname)
        if hasattr(mod, "health_router"):
            app.include_router(mod.health_router)
        app.include_router(mod.router)
    load_handlers()

    missing = assert_route_policies(app)
    if missing:
        raise RuntimeError("Routes without a declared access policy (SEC-02): " + "; ".join(missing))
    return app


app = create_app()
