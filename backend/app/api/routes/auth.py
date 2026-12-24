from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse

from app.core.config import settings
from app.schemas.auth import AuthenticatedUser
from app.security.dependencies import (
    get_security_store,
    validate_request_origin,
    verify_csrf_token,
)
from app.security.rate_limiter import enforce_auth_rate_limit
from app.security.store import SecurityStore
from app.services.auth_service import (
    AuthConfigError,
    AuthServiceError,
    OAuthStateError,
    build_authorization_url,
    exchange_code_and_create_session,
    get_authenticated_session,
    revoke_session,
    verify_oauth_state_binding,
)

OAUTH_STATE_COOKIE_NAME = "pr_sentinel_oauth_state"
OAUTH_STATE_COOKIE_PATH = "/api/auth/callback"

router = APIRouter(
    prefix="/auth",
    tags=["Authentication"],
    dependencies=[Depends(enforce_auth_rate_limit)],
)


def _clear_oauth_state_cookie(response: Response) -> None:
    response.delete_cookie(
        key=OAUTH_STATE_COOKIE_NAME,
        path=OAUTH_STATE_COOKIE_PATH,
        httponly=True,
        samesite="lax",
        secure=settings.session_cookie_secure,
    )


def _error_status_for_auth(exc: AuthServiceError) -> int:
    if isinstance(exc, OAuthStateError):
        return 400
    if isinstance(exc, AuthConfigError):
        return 503
    return 502


def _raise_auth_http_error(exc: AuthServiceError) -> None:
    raise HTTPException(
        status_code=_error_status_for_auth(exc),
        detail=str(exc),
    ) from exc


def _callback_error_response(status_code: int, detail: str) -> JSONResponse:
    response = JSONResponse(status_code=status_code, content={"detail": detail})
    _clear_oauth_state_cookie(response)
    return response


@router.get("/login")
def login(store: SecurityStore = Depends(get_security_store)) -> RedirectResponse:
    """Start GitHub OAuth authorization-code flow with browser-bound state and PKCE (S256)."""
    try:
        authorize_url, state = build_authorization_url(store)
    except AuthServiceError as exc:
        _raise_auth_http_error(exc)

    response = RedirectResponse(url=authorize_url, status_code=302)
    response.set_cookie(
        key=OAUTH_STATE_COOKIE_NAME,
        value=state,
        max_age=settings.oauth_state_ttl_seconds,
        path=OAUTH_STATE_COOKIE_PATH,
        httponly=True,
        samesite="lax",
        secure=settings.session_cookie_secure,
    )
    return response


@router.get("/callback")
def callback(
    request: Request,
    code: Optional[str] = Query(default=None),
    state: Optional[str] = Query(default=None),
    error: Optional[str] = Query(default=None),
    store: SecurityStore = Depends(get_security_store),
) -> Response:
    """Handle GitHub OAuth callback with browser-binding check and correlation-cookie cleanup."""
    cookie_state = request.cookies.get(OAUTH_STATE_COOKIE_NAME)

    try:
        verified_state = verify_oauth_state_binding(state, cookie_state)
    except OAuthStateError as exc:
        # Never consume stored server-side state when browser binding fails
        return _callback_error_response(400, str(exc))

    if error:
        # Safe to consume only after confirming this browser owns the state
        store.consume_oauth_state(verified_state)
        return _callback_error_response(
            400,
            "GitHub authorization was denied or failed.",
        )

    try:
        session_record = exchange_code_and_create_session(
            store,
            code=code or "",
            state=verified_state,
        )
    except AuthServiceError as exc:
        return _callback_error_response(_error_status_for_auth(exc), str(exc))
    except Exception:
        # Clear correlation cookie and never leak internal details or credentials
        return _callback_error_response(
            500,
            "An unexpected internal server error occurred.",
        )

    # Always redirect to the configured frontend URL (never user-supplied redirect target)
    response = RedirectResponse(url=settings.frontend_app_url, status_code=302)
    _clear_oauth_state_cookie(response)
    response.set_cookie(
        key=settings.session_cookie_name,
        value=session_record.session_id,
        max_age=settings.session_ttl_seconds,
        path="/",
        httponly=True,
        samesite="lax",
        secure=settings.session_cookie_secure,
    )
    return response


@router.get("/me", response_model=AuthenticatedUser)
def get_me(
    request: Request,
    store: SecurityStore = Depends(get_security_store),
) -> AuthenticatedUser:
    """Return the minimal authenticated user profile or 401 if unauthenticated."""
    session_id = request.cookies.get(settings.session_cookie_name)
    session_record = get_authenticated_session(store, session_id)
    if session_record is None:
        raise HTTPException(status_code=401, detail="Authentication required.")

    return AuthenticatedUser(
        user_id=session_record.user_id,
        username=session_record.username,
        avatar_url=session_record.avatar_url,
        csrf_token=session_record.csrf_token,
    )


@router.post("/logout")
def logout(
    request: Request,
    response: Response,
    store: SecurityStore = Depends(get_security_store),
) -> dict[str, str]:
    """Delete server-side session and clear the HTTP-only session cookie.

    Requires valid Origin and X-CSRF-Token when an active session exists; remains
    safely idempotent when the session is already absent or expired.
    """
    session_id = request.cookies.get(settings.session_cookie_name)
    active_session = get_authenticated_session(store, session_id)
    if active_session is not None:
        validate_request_origin(request)
        verify_csrf_token(request, active_session)
        revoke_session(store, session_id)

    response.delete_cookie(
        key=settings.session_cookie_name,
        path="/",
        httponly=True,
        samesite="lax",
        secure=settings.session_cookie_secure,
    )
    return {"status": "logged_out"}
