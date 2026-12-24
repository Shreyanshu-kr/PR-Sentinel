import threading
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Callable, Optional

from app.core.config import settings
from app.security.rate_limiter import LeaseGuard
from app.security.store import SecurityStore
from app.schemas.github import FileContentResponse, RepositoryInfo, RepositoryTreeResponse
from app.schemas.repository_review import (
    CategoryCounts,
    FileReviewGroup,
    RepositoryReviewRequest,
    RepositoryReviewResponse,
    RepositoryReviewStatus,
    SeverityCounts,
    SkippedFile,
)
from app.schemas.review import (
    FileReviewRequest,
    FileReviewResponse,
    ReviewFinding,
    ScannerStatus,
    ScannerToolResult,
    StaticAnalysisStatus,
    StaticAnalysisSummary,
)
from app.services.ai_provider import (
    AIReviewProvider,
    GeminiBudgetExceeded,
    ReviewLeaseLostError,
    ReviewServiceError,
)
from app.services.github_service import (
    GitHubServiceError,
    fetch_file_content,
    fetch_repository_info,
    fetch_repository_tree,
    parse_github_url,
    validate_branch_name,
)
from app.services.repository_file_selector import select_repository_files
from app.services.review_service import StaticAnalysisRunner, review_file

RepoInfoFetcher = Callable[[str, str], RepositoryInfo]
RepoTreeFetcher = Callable[[str, str, Optional[str]], RepositoryTreeResponse]
FileFetcher = Callable[[str, str, str, Optional[str]], FileContentResponse]
FileReviewer = Callable[[FileReviewRequest], FileReviewResponse]

_SEVERITY_RANK: dict[str, int] = {
    "critical": 4,
    "high": 3,
    "medium": 2,
    "low": 1,
}


def _normalize_whitespace(text: str) -> str:
    return " ".join(text.split())


def _deduplicate_repository_findings(
    findings: list[ReviewFinding],
) -> list[ReviewFinding]:
    """Deduplicate findings across the repository while keeping per-tool source attribution."""
    best_by_key: dict[tuple[str, str, str, str, Optional[int], str], ReviewFinding] = {}
    order: list[tuple[str, str, str, str, Optional[int], str]] = []

    for finding in findings:
        norm_title = _normalize_whitespace(finding.title).lower()
        norm_evidence = (
            _normalize_whitespace(finding.evidence).lower()
            if finding.line_number is None
            else ""
        )
        key = (
            finding.file_path,
            finding.source,
            finding.category,
            norm_title,
            finding.line_number,
            norm_evidence,
        )
        existing = best_by_key.get(key)
        if existing is None:
            best_by_key[key] = finding
            order.append(key)
        elif _SEVERITY_RANK[finding.severity] > _SEVERITY_RANK[existing.severity]:
            best_by_key[key] = finding

    return [best_by_key[key] for key in order]


def _aggregate_static_analysis(
    summaries: list[StaticAnalysisSummary],
) -> StaticAnalysisSummary:
    if not summaries:
        return StaticAnalysisSummary(status="skipped", tools=[])

    tool_statuses: dict[str, list[ScannerStatus]] = defaultdict(list)
    tool_counts: dict[str, int] = defaultdict(int)
    tool_messages: dict[str, Optional[str]] = {}

    for summary in summaries:
        for tool in summary.tools:
            tool_statuses[tool.name].append(tool.status)
            tool_counts[tool.name] += tool.findings_count
            if tool.message and tool.name not in tool_messages:
                tool_messages[tool.name] = tool.message

    tools: list[ScannerToolResult] = []
    for name in ("bandit", "semgrep"):
        statuses = tool_statuses.get(name, [])
        if not statuses:
            continue
        non_skipped = [s for s in statuses if s != "skipped"]
        if not non_skipped:
            merged_status: ScannerStatus = "skipped"
        elif any(s == "completed" for s in non_skipped):
            merged_status = "completed"
        elif all(s == "unavailable" for s in non_skipped):
            merged_status = "unavailable"
        elif any(s == "timed_out" for s in non_skipped):
            merged_status = "timed_out"
        else:
            merged_status = "failed"

        tools.append(
            ScannerToolResult(
                name=name,
                status=merged_status,
                findings_count=tool_counts[name],
                message=tool_messages.get(name),
            )
        )

    all_tool_statuses = [t.status for t in tools]
    non_skipped_tools = [s for s in all_tool_statuses if s != "skipped"]
    overall: StaticAnalysisStatus
    if not non_skipped_tools:
        overall = "skipped"
    elif all(s == "completed" for s in non_skipped_tools):
        overall = "completed"
    elif any(s == "completed" for s in non_skipped_tools):
        overall = "partial"
    elif all(s == "unavailable" for s in non_skipped_tools):
        overall = "unavailable"
    elif any(s == "unavailable" for s in non_skipped_tools):
        overall = "partial"
    else:
        overall = "failed"

    return StaticAnalysisSummary(status=overall, tools=tools)


def _group_findings_by_file(findings: list[ReviewFinding]) -> list[FileReviewGroup]:
    grouped: dict[str, list[ReviewFinding]] = defaultdict(list)
    for finding in findings:
        grouped[finding.file_path].append(finding)

    groups = [
        FileReviewGroup(
            file_path=file_path,
            findings_count=len(file_findings),
            findings=sorted(
                file_findings,
                key=lambda f: (-_SEVERITY_RANK[f.severity], f.line_number or 0, f.title),
            ),
        )
        for file_path, file_findings in grouped.items()
    ]
    groups.sort(key=lambda g: (-g.findings_count, g.file_path.lower()))
    return groups


def _count_severities(findings: list[ReviewFinding]) -> SeverityCounts:
    counts = {"critical": 0, "high": 0, "medium": 0, "low": 0}
    for f in findings:
        counts[f.severity] += 1
    return SeverityCounts(**counts)


def _count_categories(findings: list[ReviewFinding]) -> CategoryCounts:
    counts = {"bug": 0, "security": 0, "performance": 0, "code_quality": 0}
    for f in findings:
        counts[f.category] += 1
    return CategoryCounts(**counts)


def _build_repository_summary(
    *,
    full_name: str,
    analyzed_count: int,
    skipped_count: int,
    failed_count: int,
    total_findings: int,
    severity_counts: SeverityCounts,
) -> str:
    if analyzed_count == 0 and failed_count == 0:
        return (
            f"No eligible source files were analyzed in {full_name} "
            f"({skipped_count} file(s) skipped)."
        )

    base = (
        f"Analyzed {analyzed_count} source file(s) in {full_name} "
        f"({skipped_count} skipped)"
    )
    if total_findings == 0:
        detail = "and identified no findings."
    else:
        detail = (
            f"and found {total_findings} potential issue(s) "
            f"({severity_counts.critical} critical, {severity_counts.high} high, "
            f"{severity_counts.medium} medium, {severity_counts.low} low)."
        )

    if failed_count > 0:
        return f"{base} {detail} {failed_count} file(s) could not be completed due to errors."
    return f"{base} {detail}"


def review_repository(
    request: RepositoryReviewRequest,
    *,
    repo_info_fetcher: Optional[RepoInfoFetcher] = None,
    repo_tree_fetcher: Optional[RepoTreeFetcher] = None,
    file_fetcher: Optional[FileFetcher] = None,
    file_reviewer: Optional[FileReviewer] = None,
    ai_provider: Optional[AIReviewProvider] = None,
    static_analysis_runner: Optional[StaticAnalysisRunner] = None,
    security_store: Optional[SecurityStore] = None,
    lease_guard: Optional[LeaseGuard] = None,
) -> RepositoryReviewResponse:
    """Discover eligible files, run bounded AI + static analysis, and aggregate findings."""
    owner, repo = parse_github_url(request.url)
    requested_branch = validate_branch_name(request.branch)

    active_info_fetcher = repo_info_fetcher or fetch_repository_info
    active_tree_fetcher = repo_tree_fetcher or fetch_repository_tree
    active_file_fetcher = file_fetcher or fetch_file_content

    if file_reviewer is not None:
        active_file_reviewer = file_reviewer
    else:
        def active_file_reviewer(file_req: FileReviewRequest) -> FileReviewResponse:
            return review_file(
                file_req,
                provider=ai_provider,
                static_analysis_runner=static_analysis_runner,
                security_store=security_store,
                lease_guard=lease_guard,
            )

    repo_info = active_info_fetcher(owner, repo)
    target_branch = requested_branch or repo_info.default_branch
    tree = active_tree_fetcher(owner, repo, target_branch)

    max_files = (
        min(request.max_files, settings.repo_review_max_files)
        if request.max_files is not None
        else settings.repo_review_max_files
    )
    max_file_bytes = settings.repo_review_max_file_bytes
    max_total_bytes = settings.repo_review_max_total_bytes

    discovered_blobs = [item for item in tree.items if item.type == "blob"]
    eligible_files, skipped_files = select_repository_files(
        discovered_blobs,
        max_files=max_files,
        max_file_bytes=max_file_bytes,
        max_total_bytes=max_total_bytes,
    )

    warnings: list[str] = []
    if tree.truncated or tree.limit_reached:
        warnings.append(
            "Repository file tree was truncated due to repository size limits; "
            "not all files were discovered."
        )

    abort_event = threading.Event()
    abort_error_lock = threading.Lock()
    captured_abort_error: list[ReviewServiceError] = []

    def _should_abort() -> bool:
        return abort_event.is_set() or (lease_guard is not None and lease_guard.is_lost())

    def _record_abort(exc: ReviewServiceError) -> None:
        with abort_error_lock:
            if not captured_abort_error:
                captured_abort_error.append(exc)
        abort_event.set()

    def _process_one(path: str) -> tuple[str, Optional[FileReviewResponse], Optional[SkippedFile], Optional[str]]:
        if _should_abort():
            return path, None, None, None

        try:
            content_resp = active_file_fetcher(owner, repo, path, target_branch)
        except (GitHubServiceError, ReviewServiceError) as exc:
            return path, None, None, f"Failed to fetch {path}: {exc}"
        except Exception:
            return path, None, None, f"Unexpected error while fetching {path}."

        if _should_abort():
            return path, None, None, None

        if content_resp.is_binary or content_resp.content is None:
            return path, None, SkippedFile(path=path, reason="Binary or unreadable file"), None

        actual_bytes = len(content_resp.content.encode("utf-8"))
        if actual_bytes == 0:
            return path, None, SkippedFile(path=path, reason="Empty file"), None
        if actual_bytes > max_file_bytes:
            return (
                path,
                None,
                SkippedFile(
                    path=path,
                    reason=f"File exceeds individual size limit ({actual_bytes:,} > {max_file_bytes:,} bytes)",
                ),
                None,
            )

        try:
            review_resp = active_file_reviewer(
                FileReviewRequest(
                    source_code=content_resp.content,
                    file_path=content_resp.path,
                    language=content_resp.language if content_resp.language != "text" else None,
                )
            )
            return path, review_resp, None, None
        except (GeminiBudgetExceeded, ReviewLeaseLostError) as exc:
            _record_abort(exc)
            raise
        except ReviewServiceError as exc:
            return path, None, None, f"Review failed for {path}: {exc}"
        except Exception:
            return path, None, None, f"Unexpected error while reviewing {path}."

    all_findings: list[ReviewFinding] = []
    static_summaries: list[StaticAnalysisSummary] = []
    analyzed_count = 0
    failed_count = 0

    if eligible_files:
        max_workers = min(settings.repo_review_max_concurrency, len(eligible_files))
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = [
                executor.submit(_process_one, item.path) for item in eligible_files
            ]
            for future in as_completed(futures):
                if _should_abort():
                    for pending in futures:
                        pending.cancel()
                    break
                try:
                    _path, review_resp, runtime_skip, warning_msg = future.result()
                except (GeminiBudgetExceeded, ReviewLeaseLostError) as exc:
                    _record_abort(exc)
                    for pending in futures:
                        pending.cancel()
                    break
                if runtime_skip is not None:
                    skipped_files.append(runtime_skip)
                elif warning_msg is not None:
                    failed_count += 1
                    warnings.append(warning_msg)
                elif review_resp is not None:
                    analyzed_count += 1
                    all_findings.extend(review_resp.findings)
                    if review_resp.static_analysis is not None:
                        static_summaries.append(review_resp.static_analysis)

        if captured_abort_error:
            raise captured_abort_error[0]
        if lease_guard is not None and lease_guard.is_lost():
            raise ReviewLeaseLostError(
                "Repository review stopped because concurrency lease ownership was lost."
            )

    deduped_findings = _deduplicate_repository_findings(all_findings)
    severity_counts = _count_severities(deduped_findings)
    category_counts = _count_categories(deduped_findings)
    findings_by_file = _group_findings_by_file(deduped_findings)
    static_analysis = _aggregate_static_analysis(static_summaries)

    overall_status: RepositoryReviewStatus
    if failed_count > 0:
        overall_status = "partial"
    elif deduped_findings:
        overall_status = "needs_attention"
    else:
        overall_status = "passed"

    summary = _build_repository_summary(
        full_name=repo_info.full_name,
        analyzed_count=analyzed_count,
        skipped_count=len(skipped_files),
        failed_count=failed_count,
        total_findings=len(deduped_findings),
        severity_counts=severity_counts,
    )

    return RepositoryReviewResponse(
        repository=repo_info,
        branch=target_branch,
        overall_status=overall_status,
        summary=summary,
        total_discovered_files=len(discovered_blobs),
        total_analyzed_files=analyzed_count,
        total_findings=len(deduped_findings),
        severity_counts=severity_counts,
        category_counts=category_counts,
        findings=deduped_findings,
        findings_by_file=findings_by_file,
        skipped_files=skipped_files,
        warnings=warnings,
        static_analysis=static_analysis,
    )
