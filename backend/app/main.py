from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes.github import router as github_router
from app.api.routes.health import router as health_router
from app.api.routes.review import router as review_router
from app.core.config import settings


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="Backend API for PR Sentinel — AI-Powered Code Review & Repository Intelligence Platform.",
    )

    # Restrict CORS to configured origins and required methods/headers only
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "Accept"],
    )

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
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
