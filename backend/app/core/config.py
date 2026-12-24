import ipaddress
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import List
from urllib.parse import urlparse

from dotenv import load_dotenv

# Explicitly load backend/.env regardless of current working directory
_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"
load_dotenv(dotenv_path=_ENV_FILE)


def _parse_origins(raw: str) -> List[str]:
    return [origin.strip() for origin in raw.split(",") if origin.strip()]


def _parse_bool(raw: str) -> bool:
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _parse_positive_float(raw: str, default: float) -> float:
    try:
        value = float(raw)
    except ValueError:
        return default
    return value if value > 0 else default


def _parse_positive_int(raw: str, default: int) -> int:
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if value > 0 else default


@dataclass(frozen=True)
class Settings:
    app_name: str = os.getenv("APP_NAME", "PR Sentinel API")
    app_version: str = os.getenv("APP_VERSION", "0.5.0")
    environment: str = field(
        default_factory=lambda: os.getenv("ENVIRONMENT", "development").strip().lower()
    )
    cors_origins: List[str] = field(
        default_factory=lambda: _parse_origins(
            os.getenv(
                "BACKEND_CORS_ORIGINS",
                "http://localhost:5173,http://127.0.0.1:5173",
            )
        )
    )
    github_api_base_url: str = os.getenv(
        "GITHUB_API_BASE_URL", "https://api.github.com"
    ).rstrip("/")
    github_request_timeout: float = float(
        os.getenv("GITHUB_REQUEST_TIMEOUT", "10.0")
    )
    github_max_file_bytes: int = int(
        os.getenv("GITHUB_MAX_FILE_BYTES", str(256 * 1024))
    )
    github_max_tree_items: int = int(
        os.getenv("GITHUB_MAX_TREE_ITEMS", "1000")
    )
    # Optional: set GITHUB_TOKEN in backend/.env for higher rate limits.
    # Never expose this token to the frontend or log it.
    github_token: str | None = os.getenv("GITHUB_TOKEN") or None
    # Gemini AI review settings (server-side only; never expose or log API key)
    gemini_api_key: str | None = os.getenv("GEMINI_API_KEY") or None
    gemini_model: str = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
    gemini_api_base_url: str = os.getenv(
        "GEMINI_API_BASE_URL",
        "https://generativelanguage.googleapis.com/v1beta",
    ).rstrip("/")
    ai_request_timeout: float = float(os.getenv("AI_REQUEST_TIMEOUT", "30.0"))
    ai_max_source_bytes: int = int(
        os.getenv("AI_MAX_SOURCE_BYTES", str(100 * 1024))
    )
    # Static analysis settings (Bandit + Semgrep; Phase 3.3)
    static_analysis_enabled: bool = _parse_bool(
        os.getenv("STATIC_ANALYSIS_ENABLED", "true")
    )
    bandit_enabled: bool = _parse_bool(os.getenv("BANDIT_ENABLED", "true"))
    semgrep_enabled: bool = _parse_bool(os.getenv("SEMGREP_ENABLED", "true"))
    static_analysis_timeout: float = _parse_positive_float(
        os.getenv("STATIC_ANALYSIS_TIMEOUT", "15.0"),
        default=15.0,
    )
    static_analysis_max_output_bytes: int = int(
        os.getenv("STATIC_ANALYSIS_MAX_OUTPUT_BYTES", str(512 * 1024))
    )
    # Full repository review limits (Phase 3.5)
    repo_review_max_files: int = max(1, int(os.getenv("REPO_REVIEW_MAX_FILES", "10")))
    repo_review_max_file_bytes: int = max(
        1024, int(os.getenv("REPO_REVIEW_MAX_FILE_BYTES", str(64 * 1024)))
    )
    repo_review_max_total_bytes: int = max(
        1024, int(os.getenv("REPO_REVIEW_MAX_TOTAL_BYTES", str(256 * 1024)))
    )
    repo_review_max_concurrency: int = max(
        1, min(5, int(os.getenv("REPO_REVIEW_MAX_CONCURRENCY", "3")))
    )
    # Authentication, session, and usage-limit settings (Phase 3.6.2)
    github_oauth_client_id: str | None = os.getenv("GITHUB_OAUTH_CLIENT_ID") or None
    github_oauth_client_secret: str | None = (
        os.getenv("GITHUB_OAUTH_CLIENT_SECRET") or None
    )
    github_oauth_redirect_uri: str = os.getenv(
        "GITHUB_OAUTH_REDIRECT_URI",
        "http://localhost:5173/api/auth/callback",
    ).strip()
    frontend_app_url: str = os.getenv(
        "FRONTEND_APP_URL",
        "http://localhost:5173",
    ).rstrip("/")
    session_cookie_name: str = (
        os.getenv("SESSION_COOKIE_NAME", "pr_sentinel_session").strip()
        or "pr_sentinel_session"
    )
    session_cookie_secure: bool = field(
        default_factory=lambda: _parse_bool(
            os.getenv(
                "SESSION_COOKIE_SECURE",
                "true"
                if os.getenv("ENVIRONMENT", "development").strip().lower() == "production"
                else "false",
            )
        )
    )
    session_ttl_seconds: int = _parse_positive_int(
        os.getenv("SESSION_TTL_SECONDS", "86400"),
        default=86400,
    )
    oauth_state_ttl_seconds: int = _parse_positive_int(
        os.getenv("OAUTH_STATE_TTL_SECONDS", "600"),
        default=600,
    )
    # Optional Redis settings for multi-worker production SecurityStore
    redis_url: str | None = os.getenv("REDIS_URL") or None
    redis_key_prefix: str = (
        os.getenv("REDIS_KEY_PREFIX", "pr_sentinel").strip() or "pr_sentinel"
    )
    redis_socket_timeout: float = _parse_positive_float(
        os.getenv("REDIS_SOCKET_TIMEOUT", "2.0"),
        default=2.0,
    )
    redis_connect_timeout: float = _parse_positive_float(
        os.getenv("REDIS_CONNECT_TIMEOUT", "2.0"),
        default=2.0,
    )
    redis_max_connections: int = _parse_positive_int(
        os.getenv("REDIS_MAX_CONNECTIONS", "20"),
        default=20,
    )
    # Explicit opt-in ONLY for single-worker production using InMemorySecurityStore.
    # This flag does NOT detect or enforce the actual worker process count.
    allow_in_memory_store_in_production: bool = field(
        default_factory=lambda: _parse_bool(
            os.getenv("ALLOW_IN_MEMORY_STORE_IN_PRODUCTION", "false")
        )
    )
    # Rate limits (requests per minute)
    rate_limit_file_reviews_per_minute: int = _parse_positive_int(
        os.getenv("RATE_LIMIT_FILE_REVIEWS_PER_MINUTE", "10"),
        default=10,
    )
    rate_limit_repo_reviews_per_minute: int = _parse_positive_int(
        os.getenv("RATE_LIMIT_REPO_REVIEWS_PER_MINUTE", "2"),
        default=2,
    )
    rate_limit_auth_per_minute: int = _parse_positive_int(
        os.getenv("RATE_LIMIT_AUTH_PER_MINUTE", "10"),
        default=10,
    )
    rate_limit_github_per_minute: int = _parse_positive_int(
        os.getenv("RATE_LIMIT_GITHUB_PER_MINUTE", "30"),
        default=30,
    )
    # Daily quotas (per UTC day)
    daily_quota_file_reviews: int = _parse_positive_int(
        os.getenv("DAILY_QUOTA_FILE_REVIEWS", "25"),
        default=25,
    )
    daily_quota_repo_reviews: int = _parse_positive_int(
        os.getenv("DAILY_QUOTA_REPO_REVIEWS", "3"),
        default=3,
    )
    daily_gemini_call_budget: int = _parse_positive_int(
        os.getenv("DAILY_GEMINI_CALL_BUDGET", "200"),
        default=200,
    )
    # Concurrency limits
    max_concurrent_reviews_per_user: int = _parse_positive_int(
        os.getenv("MAX_CONCURRENT_REVIEWS_PER_USER", "2"),
        default=2,
    )
    max_concurrent_reviews_global: int = _parse_positive_int(
        os.getenv("MAX_CONCURRENT_REVIEWS_GLOBAL", "6"),
        default=6,
    )
    review_lease_ttl_seconds: int = _parse_positive_int(
        os.getenv("REVIEW_LEASE_TTL_SECONDS", "180"),
        default=180,
    )


settings = Settings()

_PLACEHOLDER_VALUES = {
    "changeme",
    "change-me",
    "change_me",
    "placeholder",
    "replace_me",
    "replace-me",
    "example",
    "your-client-id",
    "your_client_id",
    "your-client-secret",
    "your_client_secret",
    "your_gemini_api_key_here",
    "your-gemini-api-key-here",
    "todo",
    "xxx",
}


def _is_placeholder_secret(value: str) -> bool:
    cleaned = value.strip().lower()
    if not cleaned:
        return True
    if cleaned in _PLACEHOLDER_VALUES:
        return True
    if cleaned.startswith(("your_", "your-", "<")) or cleaned.endswith(">"):
        return True
    if "placeholder" in cleaned or "changeme" in cleaned or "your_gemini" in cleaned:
        return True
    return False


def _is_loopback_or_unspecified_host(hostname: str) -> bool:
    host = hostname.strip().lower().rstrip(".")
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return ip.ipv4_mapped.is_loopback or ip.ipv4_mapped.is_unspecified
    return ip.is_loopback or ip.is_unspecified


def _validate_production_https_url(
    raw: str,
    var_name: str,
    *,
    require_origin_only: bool = False,
    exact_path: str | None = None,
) -> None:
    cleaned = raw.strip()
    if not cleaned or "*" in cleaned or any(ch.isspace() for ch in cleaned):
        raise ValueError(f"{var_name} must be a valid explicit HTTPS URL in production.")
    try:
        parsed = urlparse(cleaned)
        port = parsed.port
    except ValueError as exc:
        raise ValueError(f"{var_name} is not a valid URL in production.") from exc
    if parsed.scheme.lower() != "https":
        raise ValueError(f"{var_name} must use HTTPS in production.")
    if not parsed.hostname:
        raise ValueError(f"{var_name} must include a hostname in production.")
    if _is_loopback_or_unspecified_host(parsed.hostname):
        raise ValueError(
            f"{var_name} must not point to localhost, loopback, or unspecified addresses in production."
        )
    if parsed.username is not None or parsed.password is not None:
        raise ValueError(f"{var_name} must not contain credentials in production.")
    if port is not None and not (1 <= port <= 65535):
        raise ValueError(f"{var_name} contains an invalid port in production.")
    if parsed.params or parsed.query or parsed.fragment:
        raise ValueError(f"{var_name} must not include query parameters or fragments in production.")
    if require_origin_only and parsed.path not in {"", "/"}:
        raise ValueError(f"{var_name} must be an origin without a path in production.")
    if exact_path is not None and parsed.path != exact_path:
        raise ValueError(
            f"{var_name} must use exact path '{exact_path}' in production."
        )


def validate_production_settings(app_settings: Settings) -> None:
    """Validate mandatory security settings when ENVIRONMENT=production.

    Never echoes secret values, URLs containing credentials, or tokens in error messages.
    """
    if app_settings.environment != "production":
        return

    if not app_settings.cors_origins:
        raise ValueError(
            "BACKEND_CORS_ORIGINS must specify at least one explicit HTTPS origin in production."
        )
    for origin in app_settings.cors_origins:
        _validate_production_https_url(
            origin,
            "BACKEND_CORS_ORIGINS",
            require_origin_only=True,
        )

    _validate_production_https_url(
        app_settings.frontend_app_url,
        "FRONTEND_APP_URL",
    )
    _validate_production_https_url(
        app_settings.github_oauth_redirect_uri,
        "GITHUB_OAUTH_REDIRECT_URI",
        exact_path="/api/auth/callback",
    )

    if not app_settings.session_cookie_secure:
        raise ValueError("SESSION_COOKIE_SECURE must be true in production.")

    if not app_settings.github_oauth_client_id or _is_placeholder_secret(
        app_settings.github_oauth_client_id
    ):
        raise ValueError(
            "GITHUB_OAUTH_CLIENT_ID must be set to a valid non-placeholder value in production."
        )

    if not app_settings.github_oauth_client_secret or _is_placeholder_secret(
        app_settings.github_oauth_client_secret
    ):
        raise ValueError(
            "GITHUB_OAUTH_CLIENT_SECRET must be set to a valid non-placeholder value in production."
        )

    if app_settings.gemini_api_key is not None and _is_placeholder_secret(
        app_settings.gemini_api_key
    ):
        raise ValueError(
            "GEMINI_API_KEY must not be a placeholder value in production."
        )
