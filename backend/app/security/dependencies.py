import hmac
from typing import Optional
from urllib.parse import urlparse

from fastapi import Depends, HTTPException, Request

from app.core.config import settings
from app.security.store import SecurityStore, SessionRecord

CSRF_HEADER_NAME = "X-CSRF-Token"


def get_security_store(request: Request) -> SecurityStore:
    """Return the application's configured SecurityStore from FastAPI state."""
    return request.app.state.security_store


def normalize_origin(raw: str) -> Optional[str]:
    """Normalize an HTTP(S) origin string strictly to 'scheme://netloc'.

    Rejects wildcards, userinfo, invalid/out-of-range ports, malformed URLs
    (including invalid IPv6 literals), paths, query strings, fragments,
    whitespace tricks, and non-HTTP(S) schemes so origin matching cannot be
    bypassed or raise server errors.
    """
    value = raw.strip()
    if not value or value == "*" or any(ch.isspace() for ch in value):
        return None
    try:
        parsed = urlparse(value)
        port = parsed.port
    except ValueError:
        return None
    if parsed.scheme.lower() not in {"http", "https"}:
        return None
    if not parsed.netloc or "*" in parsed.netloc:
        return None
    if parsed.username is not None or parsed.password is not None:
        return None
    if port is not None and not (1 <= port <= 65535):
        return None
    if parsed.path not in {"", "/"} or parsed.params or parsed.query or parsed.fragment:
        return None
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"


def validate_request_origin(request: Request) -> None:
    """Require an exact Origin header match against settings.cors_origins.

    Deliberately ignores X-Forwarded-For, Host, and Referer headers.
    """
    raw_origin = request.headers.get("origin")
    if not raw_origin:
        raise HTTPException(
            status_code=403,
            detail="Missing Origin header for state-changing request.",
        )

    normalized = normalize_origin(raw_origin)
    allowed = {
        norm for origin in settings.cors_origins if (norm := normalize_origin(origin)) is not None
    }
    if normalized is None or normalized not in allowed:
        raise HTTPException(
            status_code=403,
            detail="Request Origin is not authorized.",
        )


def verify_csrf_token(request: Request, session_record: SessionRecord) -> None:
    """Validate X-CSRF-Token against the session's stored CSRF token in constant time."""
    provided = request.headers.get(CSRF_HEADER_NAME)
    if not provided or not provided.strip():
        raise HTTPException(
            status_code=403,
            detail="Missing CSRF token.",
        )
    if not hmac.compare_digest(provided.strip(), session_record.csrf_token):
        raise HTTPException(
            status_code=403,
            detail="Invalid CSRF token.",
        )


def require_authenticated_session(
    request: Request,
    store: SecurityStore = Depends(get_security_store),
) -> SessionRecord:
    """Require a valid, non-expired server-side session from the opaque cookie."""
    session_id = request.cookies.get(settings.session_cookie_name)
    if not session_id:
        raise HTTPException(status_code=401, detail="Authentication required.")

    session_record = store.get_session(session_id)
    if session_record is None:
        raise HTTPException(status_code=401, detail="Authentication required.")

    return session_record


def require_csrf_protected_session(
    request: Request,
    session_record: SessionRecord = Depends(require_authenticated_session),
) -> SessionRecord:
    """Require a valid session, trusted Origin, and matching session-bound CSRF token."""
    validate_request_origin(request)
    verify_csrf_token(request, session_record)
    return session_record
