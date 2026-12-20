from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes.github import router as github_router
from app.api.routes.health import router as health_router
from app.api.routes.review import router as review_router
from app.core.config import settings


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="Backend API for PR Sentinel (Phase 3.1: Gemini AI Code Review Engine).",
    )

    # Allow the local Vite dev server to call this API from the browser
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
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
