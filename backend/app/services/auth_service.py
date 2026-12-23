import base64
import hashlib
import hmac
import secrets
import time
from typing import Optional
from urllib.parse import urlencode

import httpx

from app.core.config import settings
from app.security.store import OAuthStateRecord, SecurityStore, SessionRecord

GITHUB_AUTHORIZE_URL = "https://github.com/login/oauth/authorize"
GITHUB_TOKEN_URL = "https://github.com/login/oauth/access_token"
GITHUB_USER_URL = "https://api.github.com/user"
GITHUB_OAUTH_SCOPE = "read:user"
OAUTH_HTTP_TIMEOUT = 10.0


class AuthServiceError(Exception):
    """Base error for authentication and OAuth failures."""


class AuthConfigError(AuthServiceError):
    """Raised when GitHub OAuth is not properly configured."""


class OAuthStateError(AuthServiceError):
    """Raised when OAuth state is missing, invalid, expired, or reused."""


class OAuthProviderError(AuthServiceError):
    """Raised when GitHub OAuth token exchange or profile retrieval fails."""


def generate_pkce_pair() -> tuple[str, str]:
    """Generate a (code_verifier, code_challenge) pair using PKCE S256."""
    code_verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    code_challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return code_verifier, code_challenge


def verify_oauth_state_binding(
    query_state: Optional[str],
    cookie_state: Optional[str],
) -> str:
    """Verify OAuth query state matches the browser correlation cookie in constant time.

    Must be called BEFORE consuming server-side state so a mismatched request
    cannot invalidate or hijack the initiating browser's login flow.
    """
    clean_query = (query_state or "").strip()
    clean_cookie = (cookie_state or "").strip()
    if not clean_query:
        raise OAuthStateError("Missing OAuth state parameter.")
    if not clean_cookie:
        raise OAuthStateError("Missing OAuth browser correlation cookie.")
    if not hmac.compare_digest(clean_query, clean_cookie):
        raise OAuthStateError("OAuth state mismatch.")
    return clean_query


def build_authorization_url(
    store: SecurityStore,
    *,
    client_id: Optional[str] = None,
    client_secret: Optional[str] = None,
    redirect_uri: Optional[str] = None,
    state_ttl: Optional[int] = None,
    now: Optional[float] = None,
) -> tuple[str, str]:
    """Create a one-time OAuth state + PKCE verifier and return (authorize_url, state)."""
    resolved_client_id = client_id if client_id is not None else settings.github_oauth_client_id
    resolved_secret = (
        client_secret if client_secret is not None else settings.github_oauth_client_secret
    )
    resolved_redirect = (
        redirect_uri if redirect_uri is not None else settings.github_oauth_redirect_uri
    )
    ttl = state_ttl if state_ttl is not None else settings.oauth_state_ttl_seconds

    if not resolved_client_id or not resolved_secret:
        raise AuthConfigError(
            "GitHub OAuth is not configured on the server. "
            "Set GITHUB_OAUTH_CLIENT_ID and GITHUB_OAUTH_CLIENT_SECRET in backend/.env."
        )

    state = secrets.token_urlsafe(32)
    code_verifier, code_challenge = generate_pkce_pair()
    current_time = now if now is not None else time.time()

    store.save_oauth_state(
        state=state,
        record=OAuthStateRecord(
            code_verifier=code_verifier,
            redirect_to=settings.frontend_app_url,
            created_at=current_time,
            expires_at=current_time + ttl,
        ),
        ttl_seconds=ttl,
    )

    params = urlencode(
        {
            "client_id": resolved_client_id,
            "redirect_uri": resolved_redirect,
            "scope": GITHUB_OAUTH_SCOPE,
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        }
    )
    return f"{GITHUB_AUTHORIZE_URL}?{params}", state


def exchange_code_and_create_session(
    store: SecurityStore,
    *,
    code: str,
    state: Optional[str],
    client_id: Optional[str] = None,
    client_secret: Optional[str] = None,
    redirect_uri: Optional[str] = None,
    session_ttl: Optional[int] = None,
    client: Optional[httpx.Client] = None,
    now: Optional[float] = None,
) -> SessionRecord:
    """Validate single-use state, exchange code with PKCE, fetch profile, and create session.

    The GitHub access token is used solely to fetch the user profile and immediately
    discarded — it is never persisted, returned, or logged.
    """
    if not state or not state.strip():
        raise OAuthStateError("Missing OAuth state parameter.")

    oauth_record = store.consume_oauth_state(state.strip())
    if oauth_record is None:
        raise OAuthStateError("Invalid, expired, or already-used OAuth state.")

    if not code or not code.strip():
        raise OAuthStateError("Missing GitHub authorization code.")

    resolved_client_id = client_id if client_id is not None else settings.github_oauth_client_id
    resolved_secret = (
        client_secret if client_secret is not None else settings.github_oauth_client_secret
    )
    resolved_redirect = (
        redirect_uri if redirect_uri is not None else settings.github_oauth_redirect_uri
    )
    ttl = session_ttl if session_ttl is not None else settings.session_ttl_seconds

    if not resolved_client_id or not resolved_secret:
        raise AuthConfigError(
            "GitHub OAuth is not configured on the server."
        )

    own_client = client is None
    active_client = client or httpx.Client(timeout=OAUTH_HTTP_TIMEOUT)

    access_token: Optional[str] = None
    try:
        token_resp = active_client.post(
            GITHUB_TOKEN_URL,
            headers={"Accept": "application/json"},
            data={
                "client_id": resolved_client_id,
                "client_secret": resolved_secret,
                "code": code.strip(),
                "redirect_uri": resolved_redirect,
                "code_verifier": oauth_record.code_verifier,
            },
        )
        if token_resp.status_code >= 400:
            raise OAuthProviderError("GitHub OAuth token exchange failed.")

        try:
            token_data = token_resp.json()
        except ValueError as exc:
            raise OAuthProviderError("GitHub returned an invalid token response.") from exc

        if not isinstance(token_data, dict) or token_data.get("error"):
            raise OAuthProviderError("GitHub rejected the authorization code exchange.")

        raw_token = token_data.get("access_token")
        if not isinstance(raw_token, str) or not raw_token:
            raise OAuthProviderError("GitHub did not return a valid access token.")
        access_token = raw_token

        profile_resp = active_client.get(
            GITHUB_USER_URL,
            headers={
                "Authorization": f"Bearer {access_token}",
                "Accept": "application/vnd.github+json",
                "User-Agent": "PR-Sentinel/0.5.0",
            },
        )
        if profile_resp.status_code >= 400:
            raise OAuthProviderError("Failed to retrieve GitHub user profile.")

        try:
            profile = profile_resp.json()
        except ValueError as exc:
            raise OAuthProviderError("GitHub returned an invalid profile response.") from exc
    except httpx.HTTPError as exc:
        raise OAuthProviderError("Unable to communicate with GitHub OAuth service.") from exc
    finally:
        # Explicitly drop reference to the temporary access token immediately
        access_token = None
        if own_client:
            active_client.close()

    if not isinstance(profile, dict):
        raise OAuthProviderError("Unexpected GitHub user profile payload.")

    raw_user_id = profile.get("id")
    raw_login = profile.get("login")
    raw_avatar = profile.get("avatar_url")

    if raw_user_id is None or not isinstance(raw_login, str) or not raw_login:
        raise OAuthProviderError("GitHub user profile was missing required identity fields.")

    current_time = now if now is not None else time.time()
    session_record = SessionRecord(
        session_id=secrets.token_urlsafe(32),
        user_id=str(raw_user_id),
        username=raw_login,
        avatar_url=raw_avatar if isinstance(raw_avatar, str) else None,
        csrf_token=secrets.token_urlsafe(32),
        created_at=current_time,
        expires_at=current_time + ttl,
    )
    store.create_session(session_record, ttl_seconds=ttl)
    return session_record


def get_authenticated_session(
    store: SecurityStore,
    session_id: Optional[str],
) -> Optional[SessionRecord]:
    """Return active SessionRecord for session_id or None."""
    if not session_id:
        return None
    return store.get_session(session_id)


def revoke_session(store: SecurityStore, session_id: Optional[str]) -> None:
    """Revoke a session if present (safe no-op if absent)."""
    if not session_id:
        return
    store.delete_session(session_id)
