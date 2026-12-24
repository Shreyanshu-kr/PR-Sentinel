from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes.auth import router as auth_router
from app.api.routes.github import router as github_router
from app.api.routes.health import router as health_router
from app.api.routes.review import router as review_router
from app.core.config import settings, validate_production_settings
from app.security.factory import resolve_security_store
from app.security.redis_store import RedisSecurityStore
from app.security.store import SecurityStore


def create_app(security_store: Optional[SecurityStore] = None) -> FastAPI:
    # Wildcard origins are never permitted with credentialed CORS.
    if "*" in settings.cors_origins:
        raise ValueError(
            "Wildcard '*' is not allowed in BACKEND_CORS_ORIGINS when credentialed CORS is enabled."
        )

    # Resolve store eagerly so misconfiguration or production guard violations
    # fail immediately at app construction time. Never silently fall back from
    # Redis to InMemorySecurityStore.
    resolved_store, owns_store = resolve_security_store(
        settings,
        injected_store=security_store,
    )
    try:
        validate_production_settings(settings)
    except Exception:
        if owns_store and isinstance(resolved_store, RedisSecurityStore):
            resolved_store.close()
        raise

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if owns_store and isinstance(resolved_store, RedisSecurityStore):
            # Fail application startup if Redis cannot connect or authenticate.
            resolved_store.ping()
        try:
            yield
        finally:
            if owns_store and isinstance(resolved_store, RedisSecurityStore):
                resolved_store.close()

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="Backend API for PR Sentinel — AI-Powered Code Review & Repository Intelligence Platform.",
        lifespan=lifespan,
    )
    app.state.security_store = resolved_store

    # Restrict CORS to configured explicit origins and required methods/headers only
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "Accept", "X-CSRF-Token"],
        expose_headers=["Retry-After", "X-Error-Code"],
    )

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        if settings.environment == "production":
            response.headers.setdefault(
                "Strict-Transport-Security",
                "max-age=31536000; includeSubDomains",
            )
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(_request: Request, _exc: Exception):
        # Never expose raw tracebacks, internal paths, or secrets in API responses
        return JSONResponse(
            status_code=500,
            content={"detail": "An unexpected internal server error occurred."},
        )

    # Register API routes under /api
    app.include_router(health_router, prefix="/api")
    app.include_router(auth_router, prefix="/api")
    app.include_router(github_router, prefix="/api")
    app.include_router(review_router, prefix="/api")

    @app.get("/")
    def root() -> dict[str, str]:
        return {
            "message": f"Welcome to {settings.app_name}",
            "health": "/api/health",
            "docs": "/docs",
        }

    return app


app = create_app()
