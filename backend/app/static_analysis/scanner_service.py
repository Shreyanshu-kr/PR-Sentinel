from typing import Optional

from app.core.config import settings
from app.schemas.review import (
    ReviewFinding,
    ScannerToolResult,
    StaticAnalysisStatus,
    StaticAnalysisSummary,
)
from app.static_analysis.bandit_scanner import BanditScanner
from app.static_analysis.base import ScanResult, StaticScanner
from app.static_analysis.semgrep_scanner import SemgrepScanner


def _compute_overall_status(results: list[ScanResult]) -> StaticAnalysisStatus:
    if not results:
        return "skipped"

    statuses = [r.status for r in results]
    non_skipped = [s for s in statuses if s != "skipped"]
    if not non_skipped:
        return "skipped"

    completed_count = sum(1 for s in non_skipped if s == "completed")
    unavailable_count = sum(1 for s in non_skipped if s == "unavailable")

    if completed_count == len(non_skipped):
        return "completed"
    if completed_count > 0:
        return "partial"
    if unavailable_count == len(non_skipped):
        return "unavailable"
    if unavailable_count > 0:
        return "partial"
    return "failed"


def run_static_analysis(
    source_code: str,
    file_path: str,
    language: str,
    scanners: Optional[list[StaticScanner]] = None,
) -> tuple[list[ReviewFinding], StaticAnalysisSummary]:
    """Run enabled static scanners safely and return combined findings + status summary."""
    if not settings.static_analysis_enabled and scanners is None:
        return [], StaticAnalysisSummary(status="skipped", tools=[])

    active_scanners: list[StaticScanner]
    if scanners is not None:
        active_scanners = scanners
    else:
        active_scanners = []
        if settings.bandit_enabled:
            active_scanners.append(BanditScanner())
        if settings.semgrep_enabled:
            active_scanners.append(SemgrepScanner())

    results: list[ScanResult] = []
    combined_findings: list[ReviewFinding] = []
    tool_summaries: list[ScannerToolResult] = []

    for scanner in active_scanners:
        try:
            scan_result = scanner.scan(source_code, file_path, language)
        except Exception:
            # Never let an unexpected scanner bug break the overall review response
            scan_result = ScanResult(
                tool_name=scanner.name,  # type: ignore[arg-type]
                status="failed",
                findings=[],
                message=f"{scanner.name} encountered an unexpected internal error.",
            )

        results.append(scan_result)
        combined_findings.extend(scan_result.findings)
        tool_summaries.append(
            ScannerToolResult(
                name=scan_result.tool_name,
                status=scan_result.status,
                findings_count=len(scan_result.findings),
                message=scan_result.message,
            )
        )

    summary = StaticAnalysisSummary(
        status=_compute_overall_status(results),
        tools=tool_summaries,
    )
    return combined_findings, summary
