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
    app_version: str = os.getenv("APP_VERSION", "0.1.0")
    environment: str = os.getenv("ENVIRONMENT", "development")
    cors_origins: List[str] = field(
        default_factory=lambda: _parse_origins(
            os.getenv(
                "BACKEND_CORS_ORIGINS",
                "http://localhost:5173,http://127.0.0.1:5173",
            )
        )
    )


settings = Settings()
