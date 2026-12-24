from fastapi import APIRouter, Depends, HTTPException, Request

from app.schemas.repository_review import (
    RepositoryReviewRequest,
    RepositoryReviewResponse,
)
from app.schemas.review import FileReviewRequest, FileReviewResponse
from app.security.dependencies import get_security_store
from app.security.rate_limiter import (
    ERROR_GEMINI_BUDGET,
    raise_too_many_requests,
    require_file_review_admission,
    require_repo_review_admission,
)
from app.security.store import SecurityStore, SessionRecord
from app.services.ai_provider import (
    AIProviderConfigError,
    AIProviderModelUnavailableError,
    AIProviderRateLimitError,
    AIProviderTimeoutError,
    GeminiBudgetExceeded,
    InvalidReviewInputError,
    ReviewLeaseLostError,
    ReviewPayloadTooLargeError,
    ReviewServiceError,
)
from app.services.github_service import (
    FileTooLargeError,
    GitHubRateLimitError,
    GitHubServiceError,
    GitHubTimeoutError,
    InvalidFilePathError,
    InvalidGitHubUrlError,
    RepositoryNotFoundError,
    ResourceNotFoundError,
)
from app.services.repository_review_service import review_repository
from app.services.review_service import review_file

router = APIRouter(prefix="/review", tags=["AI Review"])


def _raise_http_error(exc: ReviewServiceError) -> None:
    if isinstance(exc, GeminiBudgetExceeded):
        raise_too_many_requests(
            error_code=ERROR_GEMINI_BUDGET,
            detail=str(exc),
            retry_after_seconds=exc.retry_after_seconds,
        )
    if isinstance(exc, ReviewLeaseLostError):
        raise HTTPException(
            status_code=503,
            detail="Review was stopped because its execution lease was lost. Please retry.",
        ) from exc
    if isinstance(exc, InvalidReviewInputError):
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if isinstance(exc, ReviewPayloadTooLargeError):
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    if isinstance(exc, AIProviderRateLimitError):
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    if isinstance(exc, (AIProviderConfigError, AIProviderModelUnavailableError)):
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if isinstance(exc, AIProviderTimeoutError):
        raise HTTPException(status_code=504, detail=str(exc)) from exc
    raise HTTPException(status_code=502, detail=str(exc)) from exc


def _raise_github_http_error(exc: GitHubServiceError) -> None:
    if isinstance(exc, (InvalidGitHubUrlError, InvalidFilePathError)):
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if isinstance(exc, (RepositoryNotFoundError, ResourceNotFoundError)):
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if isinstance(exc, FileTooLargeError):
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    if isinstance(exc, GitHubRateLimitError):
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    if isinstance(exc, GitHubTimeoutError):
        raise HTTPException(status_code=504, detail=str(exc)) from exc
    raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/file", response_model=FileReviewResponse)
def review_source_file(
    request: FileReviewRequest,
    http_request: Request,
    _session: SessionRecord = Depends(require_file_review_admission),
    store: SecurityStore = Depends(get_security_store),
) -> FileReviewResponse:
    """Analyze a single source file using the configured AI provider and static scanners."""
    lease_guard = getattr(http_request.state, "review_lease_guard", None)
    try:
        return review_file(request, security_store=store, lease_guard=lease_guard)
    except ReviewServiceError as exc:
        _raise_http_error(exc)
    raise AssertionError("unreachable")


@router.post("/repository", response_model=RepositoryReviewResponse)
def review_github_repository(
    request: RepositoryReviewRequest,
    http_request: Request,
    _session: SessionRecord = Depends(require_repo_review_admission),
    store: SecurityStore = Depends(get_security_store),
) -> RepositoryReviewResponse:
    """Discover eligible source files in a public GitHub repository and aggregate review findings."""
    lease_guard = getattr(http_request.state, "review_lease_guard", None)
    try:
        return review_repository(request, security_store=store, lease_guard=lease_guard)
    except GitHubServiceError as exc:
        _raise_github_http_error(exc)
    except ReviewServiceError as exc:
        _raise_http_error(exc)
    raise AssertionError("unreachable")
