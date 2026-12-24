from datetime import datetime, timezone

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.core.config import settings
from app.security.redis_store import RedisSecurityStore

router = APIRouter(tags=["Health"])


@router.get("/health")
def health_check() -> dict[str, str]:
    """Return basic service liveness and metadata."""
    return {
        "status": "ok",
        "service": settings.app_name,
        "version": settings.app_version,
        "environment": settings.environment,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/ready")
def readiness_check(request: Request) -> JSONResponse:
    """Verify configured SecurityStore readiness without exposing secrets."""
    store = getattr(request.app.state, "security_store", None)
    if store is None:
        return JSONResponse(
            status_code=503,
            content={"status": "unavailable", "store": "unconfigured"},
        )

    if isinstance(store, RedisSecurityStore):
        try:
            store.ping()
        except Exception:
            return JSONResponse(
                status_code=503,
                content={"status": "unavailable", "store": "redis"},
            )
        return JSONResponse(
            status_code=200,
            content={"status": "ready", "store": "redis"},
        )

    return JSONResponse(
        status_code=200,
        content={"status": "ready", "store": "in_memory"},
    )
