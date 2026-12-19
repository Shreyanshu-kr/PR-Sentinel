import os
from dataclasses import dataclass, field
from typing import List

from dotenv import load_dotenv

# Load variables from backend/.env if present (never hardcode secrets here)
load_dotenv()


def _parse_origins(raw: str) -> List[str]:
    return [origin.strip() for origin in raw.split(",") if origin.strip()]


@dataclass(frozen=True)
class Settings:
    app_name: str = os.getenv("APP_NAME", "PR Sentinel API")
    app_version: str = os.getenv("APP_VERSION", "0.2.0")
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


settings = Settings()
