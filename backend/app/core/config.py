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


@dataclass(frozen=True)
class Settings:
    app_name: str = os.getenv("APP_NAME", "PR Sentinel API")
    app_version: str = os.getenv("APP_VERSION", "0.3.0")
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


settings = Settings()
