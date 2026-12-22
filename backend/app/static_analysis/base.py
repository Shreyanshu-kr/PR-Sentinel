import os
import subprocess
import tempfile
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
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


@dataclass
class BoundedCommandResult:
    returncode: int
    stdout: str
    stderr: str
    output_limit_exceeded: bool = False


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


def run_bounded_subprocess(
    cmd: list[str],
    *,
    timeout: float,
    max_output_bytes: int,
    env: dict[str, str],
    input_text: Optional[str] = None,
) -> BoundedCommandResult:
    """Run a subprocess with shell=False and file-backed bounded stdout/stderr capture.

    Writing child stdout/stderr to temporary files prevents unbounded output from
    accumulating in application memory on Windows and POSIX systems.
    """
    with tempfile.TemporaryDirectory(prefix="pr_sentinel_io_") as io_dir:
        stdout_path = Path(io_dir) / "stdout.txt"
        stderr_path = Path(io_dir) / "stderr.txt"
        stdin_path = Path(io_dir) / "stdin.txt"

        stdin_handle = None
        try:
            if input_text is not None:
                stdin_path.write_text(input_text, encoding="utf-8")
                stdin_handle = stdin_path.open("rb")

            with stdout_path.open("wb") as out_f, stderr_path.open("wb") as err_f:
                proc = subprocess.Popen(
                    cmd,
                    stdin=stdin_handle,
                    stdout=out_f,
                    stderr=err_f,
                    shell=False,
                    env=env,
                )

                deadline = time.monotonic() + timeout
                output_limit_exceeded = False
                while proc.poll() is None:
                    if time.monotonic() >= deadline:
                        proc.kill()
                        proc.wait()
                        raise subprocess.TimeoutExpired(cmd=cmd, timeout=timeout)

                    if stdout_path.exists() and stdout_path.stat().st_size > max_output_bytes:
                        output_limit_exceeded = True
                        proc.kill()
                        proc.wait()
                        break

                    time.sleep(0.05)

                if not output_limit_exceeded and stdout_path.exists():
                    if stdout_path.stat().st_size > max_output_bytes:
                        output_limit_exceeded = True

                returncode = proc.returncode if proc.returncode is not None else -1
        finally:
            if stdin_handle is not None:
                stdin_handle.close()

        if output_limit_exceeded:
            return BoundedCommandResult(
                returncode=returncode,
                stdout="",
                stderr="",
                output_limit_exceeded=True,
            )

        stdout_bytes = stdout_path.read_bytes()[:max_output_bytes] if stdout_path.exists() else b""
        stderr_bytes = stderr_path.read_bytes()[:max_output_bytes] if stderr_path.exists() else b""
        return BoundedCommandResult(
            returncode=returncode,
            stdout=stdout_bytes.decode("utf-8", errors="replace"),
            stderr=stderr_bytes.decode("utf-8", errors="replace"),
            output_limit_exceeded=False,
        )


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
