import json
import subprocess
import sys
from typing import Any, Optional

from app.core.config import settings
from app.schemas.review import ConfidenceLevel, ReviewFinding, SeverityLevel
from app.static_analysis.base import (
    ScanResult,
    StaticScanner,
    build_safe_subprocess_env,
    extract_evidence_from_source,
)

_BANDIT_SEVERITY_MAP: dict[str, SeverityLevel] = {
    "HIGH": "high",
    "MEDIUM": "medium",
    "LOW": "low",
    "UNDEFINED": "low",
}

_BANDIT_CONFIDENCE_MAP: dict[str, ConfidenceLevel] = {
    "HIGH": "high",
    "MEDIUM": "medium",
    "LOW": "low",
    "UNDEFINED": "low",
}


class BanditScanner(StaticScanner):
    """Static Python security scanner powered by Bandit via stdin."""

    def __init__(
        self,
        python_executable: Optional[str] = None,
        timeout: Optional[float] = None,
        max_output_bytes: Optional[int] = None,
    ) -> None:
        self._python_executable = python_executable or sys.executable
        self._timeout = (
            timeout if timeout is not None else settings.static_analysis_timeout
        )
        self._max_output_bytes = (
            max_output_bytes
            if max_output_bytes is not None
            else settings.static_analysis_max_output_bytes
        )

    @property
    def name(self) -> str:
        return "bandit"

    def scan(
        self,
        source_code: str,
        file_path: str,
        language: str,
    ) -> ScanResult:
        if language.lower() != "python":
            return ScanResult(
                tool_name="bandit",
                status="skipped",
                message="Bandit runs only on Python source files.",
            )

        cmd = [
            self._python_executable,
            "-m",
            "bandit",
            "-f",
            "json",
            "-q",
            "-",
        ]

        try:
            completed = subprocess.run(
                cmd,
                input=source_code,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self._timeout,
                shell=False,
                env=build_safe_subprocess_env(),
            )
        except FileNotFoundError:
            return ScanResult(
                tool_name="bandit",
                status="unavailable",
                message="Bandit executable was not found in the active environment.",
            )
        except subprocess.TimeoutExpired:
            return ScanResult(
                tool_name="bandit",
                status="timed_out",
                message="Bandit scan timed out before completing.",
            )
        except OSError:
            return ScanResult(
                tool_name="bandit",
                status="failed",
                message="Bandit process could not be executed safely.",
            )

        stderr_lower = (completed.stderr or "").lower()
        if "no module named bandit" in stderr_lower:
            return ScanResult(
                tool_name="bandit",
                status="unavailable",
                message="Bandit is not installed in the backend Python environment.",
            )

        # Bandit exits 0 (no issues) or 1 (issues found). Higher codes indicate errors.
        if completed.returncode not in (0, 1):
            return ScanResult(
                tool_name="bandit",
                status="failed",
                message=f"Bandit exited with unexpected status code {completed.returncode}.",
            )

        stdout = completed.stdout or ""
        if len(stdout.encode("utf-8")) > self._max_output_bytes:
            return ScanResult(
                tool_name="bandit",
                status="failed",
                message="Bandit output exceeded the configured size limit.",
            )

        if not stdout.strip():
            return ScanResult(
                tool_name="bandit",
                status="failed",
                message="Bandit returned empty output.",
            )

        try:
            payload = json.loads(stdout)
        except ValueError:
            return ScanResult(
                tool_name="bandit",
                status="failed",
                message="Bandit returned invalid JSON output.",
            )

        if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
            return ScanResult(
                tool_name="bandit",
                status="failed",
                message="Bandit JSON output did not match expected format.",
            )

        findings = self._normalize_results(payload["results"], source_code, file_path)
        return ScanResult(
            tool_name="bandit",
            status="completed",
            findings=findings,
        )

    @staticmethod
    def _normalize_results(
        results: list[Any],
        source_code: str,
        submitted_file_path: str,
    ) -> list[ReviewFinding]:
        total_lines = max(len(source_code.splitlines()), 1)
        findings: list[ReviewFinding] = []

        for item in results:
            if not isinstance(item, dict):
                continue

            raw_line = item.get("line_number")
            line_number: Optional[int] = None
            if (
                not isinstance(raw_line, bool)
                and isinstance(raw_line, int)
                and 1 <= raw_line <= total_lines
            ):
                line_number = raw_line

            evidence = extract_evidence_from_source(source_code, line_number)
            if not evidence:
                continue

            test_id = str(item.get("test_id") or "").strip()
            test_name = str(item.get("test_name") or "security_check").strip()
            issue_text = str(item.get("issue_text") or "Potential security issue detected by Bandit.").strip()
            title_prefix = f"Bandit {test_id}: " if test_id else "Bandit: "
            title = f"{title_prefix}{test_name.replace('_', ' ')}"[:200]

            severity = _BANDIT_SEVERITY_MAP.get(
                str(item.get("issue_severity") or "LOW").upper(), "low"
            )
            confidence = _BANDIT_CONFIDENCE_MAP.get(
                str(item.get("issue_confidence") or "LOW").upper(), "low"
            )

            more_info = item.get("more_info")
            suggestion = (
                f"Review this Bandit finding and replace the unsafe pattern with a safer alternative. Reference: {more_info}"
                if isinstance(more_info, str) and more_info.startswith("https://")
                else "Review this Bandit finding and replace the unsafe pattern with a safer alternative."
            )

            findings.append(
                ReviewFinding(
                    title=title,
                    description=issue_text[:2000],
                    severity=severity,
                    confidence=confidence,
                    category="security",
                    file_path=submitted_file_path,
                    line_number=line_number,
                    evidence=evidence,
                    suggestion=suggestion[:2000],
                    source="bandit",
                )
            )

        return findings
