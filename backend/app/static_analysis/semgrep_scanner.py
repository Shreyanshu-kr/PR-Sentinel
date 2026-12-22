import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Optional

from app.core.config import settings
from app.schemas.review import ConfidenceLevel, FindingCategory, ReviewFinding, SeverityLevel
from app.static_analysis.base import (
    ScanResult,
    StaticScanner,
    build_safe_subprocess_env,
    extract_evidence_from_source,
    run_bounded_subprocess,
)

# Allowlisted extensions derived ONLY from the normalized language name.
# User-supplied file_path is NEVER used as a filesystem path.
_LANGUAGE_TO_EXTENSION: dict[str, str] = {
    "python": ".py",
    "javascript": ".js",
    "typescript": ".ts",
    "java": ".java",
    "c": ".c",
    "cpp": ".cpp",
    "html": ".html",
}

_SEMGREP_SEVERITY_MAP: dict[str, SeverityLevel] = {
    "CRITICAL": "critical",
    "ERROR": "high",
    "WARNING": "medium",
    "INFO": "low",
}

_SEMGREP_CONFIDENCE_MAP: dict[str, ConfidenceLevel] = {
    "HIGH": "high",
    "MEDIUM": "medium",
    "LOW": "low",
}

_VALID_CATEGORIES = frozenset({"bug", "security", "performance", "code_quality"})

# Explicit allowlist fallback for bundled rule IDs when metadata.category is missing.
_RULE_ID_CATEGORY_MAP: dict[str, FindingCategory] = {
    "pr-sentinel-python-command-injection": "security",
    "pr-sentinel-python-subprocess-shell": "security",
    "pr-sentinel-python-eval-exec": "security",
    "pr-sentinel-python-unsafe-deserialization": "security",
    "pr-sentinel-js-eval": "security",
    "pr-sentinel-js-innerhtml": "security",
    "pr-sentinel-react-dangerous-html": "security",
    "pr-sentinel-java-runtime-exec": "security",
    "pr-sentinel-c-unsafe-string-copy": "security",
}

_DEFAULT_RULES_PATH = Path(__file__).resolve().parent / "rules" / "semgrep.yml"


def _find_semgrep_executable() -> Optional[str]:
    """Locate the Semgrep executable in the active venv or system PATH."""
    venv_bin_dir = Path(sys.executable).resolve().parent
    for candidate_name in ("semgrep.exe", "semgrep"):
        candidate = venv_bin_dir / candidate_name
        if candidate.is_file():
            return str(candidate)
    return shutil.which("semgrep")


class SemgrepScanner(StaticScanner):
    """Multi-language static analysis scanner powered by local Semgrep rules."""

    def __init__(
        self,
        executable: Optional[str] = None,
        rules_path: Optional[Path] = None,
        timeout: Optional[float] = None,
        max_output_bytes: Optional[int] = None,
    ) -> None:
        self._executable = executable
        self._rules_path = rules_path or _DEFAULT_RULES_PATH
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
        return "semgrep"

    def scan(
        self,
        source_code: str,
        file_path: str,
        language: str,
    ) -> ScanResult:
        lang_key = language.lower()
        extension = _LANGUAGE_TO_EXTENSION.get(lang_key)
        if not extension:
            return ScanResult(
                tool_name="semgrep",
                status="skipped",
                message=f"Semgrep local rules do not cover language '{language}'.",
            )

        executable = self._executable or _find_semgrep_executable()
        if not executable:
            return ScanResult(
                tool_name="semgrep",
                status="unavailable",
                message="Semgrep executable was not found in the active environment.",
            )

        if not self._rules_path.is_file():
            return ScanResult(
                tool_name="semgrep",
                status="unavailable",
                message="Bundled Semgrep rules configuration file was not found.",
            )

        # Preserve .tsx/.jsx extension for TypeScript/JavaScript React syntax parsing
        lower_path = file_path.lower()
        if lang_key == "typescript" and lower_path.endswith(".tsx"):
            extension = ".tsx"
        elif lang_key == "javascript" and lower_path.endswith(".jsx"):
            extension = ".jsx"

        try:
            with tempfile.TemporaryDirectory(prefix="pr_sentinel_scan_") as temp_dir:
                target_path = Path(temp_dir) / f"scan_target{extension}"
                target_path.write_text(source_code, encoding="utf-8")

                cmd = [
                    executable,
                    "scan",
                    "--config",
                    str(self._rules_path),
                    "--json",
                    "--quiet",
                    "--metrics=off",
                    "--disable-version-check",
                    "--no-git-ignore",
                    str(target_path),
                ]

                completed = run_bounded_subprocess(
                    cmd,
                    timeout=self._timeout,
                    max_output_bytes=self._max_output_bytes,
                    env=build_safe_subprocess_env(),
                )
        except FileNotFoundError:
            return ScanResult(
                tool_name="semgrep",
                status="unavailable",
                message="Semgrep executable was not found in the active environment.",
            )
        except subprocess.TimeoutExpired:
            return ScanResult(
                tool_name="semgrep",
                status="timed_out",
                message="Semgrep scan timed out before completing.",
            )
        except OSError:
            return ScanResult(
                tool_name="semgrep",
                status="failed",
                message="Semgrep process could not be executed safely.",
            )

        if completed.output_limit_exceeded:
            return ScanResult(
                tool_name="semgrep",
                status="failed",
                message="Semgrep output exceeded the configured size limit.",
            )

        if completed.returncode not in (0, 1):
            return ScanResult(
                tool_name="semgrep",
                status="failed",
                message=f"Semgrep exited with unexpected status code {completed.returncode}.",
            )

        stdout = completed.stdout or ""
        if not stdout.strip():
            return ScanResult(
                tool_name="semgrep",
                status="failed",
                message="Semgrep returned empty output.",
            )

        try:
            payload = json.loads(stdout)
        except ValueError:
            return ScanResult(
                tool_name="semgrep",
                status="failed",
                message="Semgrep returned invalid JSON output.",
            )

        if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
            return ScanResult(
                tool_name="semgrep",
                status="failed",
                message="Semgrep JSON output did not match expected format.",
            )

        findings = self._normalize_results(payload["results"], source_code, file_path)
        return ScanResult(
            tool_name="semgrep",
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

            start = item.get("start") if isinstance(item.get("start"), dict) else {}
            raw_line = start.get("line")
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

            extra = item.get("extra") if isinstance(item.get("extra"), dict) else {}
            metadata = extra.get("metadata") if isinstance(extra.get("metadata"), dict) else {}

            check_id = str(item.get("check_id") or "semgrep-rule").split(".")[-1]
            title = f"Semgrep: {check_id.replace('-', ' ').replace('_', ' ')}"[:200]
            description = str(
                extra.get("message") or "Potential issue detected by Semgrep."
            ).strip()[:2000]

            severity = _SEMGREP_SEVERITY_MAP.get(
                str(extra.get("severity") or "WARNING").upper(), "medium"
            )
            raw_category = str(metadata.get("category") or "").strip().lower()
            if raw_category in _VALID_CATEGORIES:
                category: FindingCategory = raw_category  # type: ignore[assignment]
                confidence = _SEMGREP_CONFIDENCE_MAP.get(
                    str(metadata.get("confidence") or "MEDIUM").upper(), "medium"
                )
            elif check_id in _RULE_ID_CATEGORY_MAP:
                category = _RULE_ID_CATEGORY_MAP[check_id]
                confidence = _SEMGREP_CONFIDENCE_MAP.get(
                    str(metadata.get("confidence") or "MEDIUM").upper(), "medium"
                )
            else:
                # Conservative fallback for unknown/uncategorized rules
                category = "code_quality"
                confidence = "low"
            suggestion = str(
                metadata.get("suggestion")
                or "Review this Semgrep finding and remediate the flagged pattern."
            ).strip()[:2000]

            findings.append(
                ReviewFinding(
                    title=title,
                    description=description,
                    severity=severity,
                    confidence=confidence,
                    category=category,
                    file_path=submitted_file_path,
                    line_number=line_number,
                    evidence=evidence,
                    suggestion=suggestion,
                    source="semgrep",
                )
            )

        return findings
