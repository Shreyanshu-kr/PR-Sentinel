from fastapi import APIRouter, Depends, HTTPException

from app.schemas.repository_review import (
    RepositoryReviewRequest,
    RepositoryReviewResponse,
)
from app.schemas.review import FileReviewRequest, FileReviewResponse
from app.security.dependencies import require_csrf_protected_session
from app.security.store import SessionRecord
from app.services.ai_provider import (
    AIProviderConfigError,
    AIProviderModelUnavailableError,
    AIProviderRateLimitError,
    AIProviderTimeoutError,
    InvalidReviewInputError,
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
    _session: SessionRecord = Depends(require_csrf_protected_session),
) -> FileReviewResponse:
    """Analyze a single source file using the configured AI provider and static scanners."""
    try:
        return review_file(request)
    except ReviewServiceError as exc:
        _raise_http_error(exc)
    raise AssertionError("unreachable")


@router.post("/repository", response_model=RepositoryReviewResponse)
def review_github_repository(
    request: RepositoryReviewRequest,
    _session: SessionRecord = Depends(require_csrf_protected_session),
) -> RepositoryReviewResponse:
    """Discover eligible source files in a public GitHub repository and aggregate review findings."""
    try:
        return review_repository(request)
    except GitHubServiceError as exc:
        _raise_github_http_error(exc)
    except ReviewServiceError as exc:
        _raise_http_error(exc)
    raise AssertionError("unreachable")
