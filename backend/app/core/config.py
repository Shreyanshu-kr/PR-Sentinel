import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import List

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


@dataclass(frozen=True)
class Settings:
    app_name: str = os.getenv("APP_NAME", "PR Sentinel API")
    app_version: str = os.getenv("APP_VERSION", "0.5.0")
    environment: str = os.getenv("ENVIRONMENT", "development")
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


settings = Settings()
