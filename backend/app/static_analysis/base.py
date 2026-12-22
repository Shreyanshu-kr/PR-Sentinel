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


def _read_bounded_bytes(path: Path, max_bytes: int) -> bytes:
    """Read at most max_bytes from a file without loading unbounded data into memory."""
    if max_bytes <= 0 or not path.exists():
        return b""
    with path.open("rb") as handle:
        return handle.read(max_bytes)


def _terminate_process_tree(proc: subprocess.Popen[bytes]) -> None:
    """Best-effort termination of a subprocess and any child processes it spawned."""
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5.0,
                shell=False,
            )
        except (OSError, subprocess.SubprocessError):
            pass
    try:
        proc.kill()
    except OSError:
        pass
    try:
        proc.wait(timeout=5.0)
    except subprocess.TimeoutExpired:
        pass


def _output_limit_exceeded(
    stdout_path: Path,
    stderr_path: Path,
    max_output_bytes: int,
) -> bool:
    """Check whether stdout, stderr, or their combined size exceeds max_output_bytes."""
    stdout_size = stdout_path.stat().st_size if stdout_path.exists() else 0
    stderr_size = stderr_path.stat().st_size if stderr_path.exists() else 0
    return (
        stdout_size > max_output_bytes
        or stderr_size > max_output_bytes
        or (stdout_size + stderr_size) > max_output_bytes
    )


def run_bounded_subprocess(
    cmd: list[str],
    *,
    timeout: float,
    max_output_bytes: int,
    env: dict[str, str],
    input_text: Optional[str] = None,
) -> BoundedCommandResult:
    """Run a subprocess with shell=False and file-backed bounded stdout/stderr capture.

    Monitors stdout, stderr, and combined output size during execution and terminates
    the child process if max_output_bytes is exceeded. Uses bounded file reads so
    unbounded data is never loaded into application memory on Windows or POSIX.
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
                        _terminate_process_tree(proc)
                        raise subprocess.TimeoutExpired(cmd=cmd, timeout=timeout)

                    if _output_limit_exceeded(stdout_path, stderr_path, max_output_bytes):
                        output_limit_exceeded = True
                        _terminate_process_tree(proc)
                        break

                    time.sleep(0.05)

                if not output_limit_exceeded:
                    output_limit_exceeded = _output_limit_exceeded(
                        stdout_path, stderr_path, max_output_bytes
                    )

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

        stdout_bytes = _read_bounded_bytes(stdout_path, max_output_bytes)
        stderr_bytes = _read_bounded_bytes(stderr_path, max_output_bytes)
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
