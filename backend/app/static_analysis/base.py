import os
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Literal, Optional

from app.schemas.review import ReviewFinding, ScannerStatus

# Only allow safe baseline environment variables into scanner subprocesses.
# Application secrets (e.g. GEMINI_API_KEY, GITHUB_TOKEN) are NEVER inherited.
_ALLOWED_ENV_KEYS = (
    "PATH",
    "SYSTEMROOT",
    "WINDIR",
    "TEMP",
    "TMP",
    "TMPDIR",
    "HOME",
    "USERPROFILE",
    "LOCALAPPDATA",
    "APPDATA",
    "LANG",
    "LC_ALL",
)


@dataclass
class ScanResult:
    tool_name: Literal["bandit", "semgrep"]
    status: ScannerStatus
    findings: list[ReviewFinding] = field(default_factory=list)
    message: Optional[str] = None


class StaticScanner(ABC):
    """Common interface for local static-analysis scanners."""

    @property
    @abstractmethod
    def name(self) -> Literal["bandit", "semgrep"]:
        """Return the scanner identifier."""

    @abstractmethod
    def scan(
        self,
        source_code: str,
        file_path: str,
        language: str,
    ) -> ScanResult:
        """Statically inspect source code without executing it."""


def build_safe_subprocess_env() -> dict[str, str]:
    """Create a minimal child-process environment without application secrets."""
    env: dict[str, str] = {}
    for key in _ALLOWED_ENV_KEYS:
        value = os.environ.get(key)
        if value is not None:
            env[key] = value
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["SEMGREP_SEND_METRICS"] = "off"
    env["SEMGREP_ENABLE_VERSION_CHECK"] = "0"
    return env


def extract_evidence_from_source(
    source_code: str,
    line_number: Optional[int],
    max_length: int = 500,
) -> Optional[str]:
    """Extract a short verbatim excerpt from the original source at line_number."""
    if line_number is None or line_number < 1:
        return None
    lines = source_code.splitlines()
    if line_number > len(lines):
        return None
    excerpt = lines[line_number - 1].strip()
    if not excerpt:
        return None
    return excerpt[:max_length]
