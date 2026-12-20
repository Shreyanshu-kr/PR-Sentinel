from fastapi import APIRouter, HTTPException

from app.schemas.review import FileReviewRequest, FileReviewResponse
from app.services.ai_provider import (
    AIProviderConfigError,
    AIProviderModelUnavailableError,
    AIProviderRateLimitError,
    AIProviderTimeoutError,
    InvalidReviewInputError,
    ReviewPayloadTooLargeError,
    ReviewServiceError,
)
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


@router.post("/file", response_model=FileReviewResponse)
def review_source_file(request: FileReviewRequest) -> FileReviewResponse:
    """Analyze a single source file using the configured AI provider."""
    try:
        return review_file(request)
    except ReviewServiceError as exc:
        _raise_http_error(exc)
    raise AssertionError("unreachable")
