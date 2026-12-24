from abc import ABC, abstractmethod


class ReviewServiceError(Exception):
    """Base exception for AI code review failures."""


class InvalidReviewInputError(ReviewServiceError):
    """Raised when submitted review input is missing or invalid."""


class ReviewPayloadTooLargeError(ReviewServiceError):
    """Raised when submitted source code exceeds the configured size limit."""


class AIProviderConfigError(ReviewServiceError):
    """Raised when the AI provider is missing credentials or misconfigured."""


class AIProviderRateLimitError(ReviewServiceError):
    """Raised when the AI provider rate limit or quota is exceeded."""


class GeminiBudgetExceeded(AIProviderRateLimitError):
    """Raised when the global daily outbound Gemini API call budget is exhausted."""

    def __init__(self, message: str, retry_after_seconds: int) -> None:
        super().__init__(message)
        self.retry_after_seconds = max(1, int(retry_after_seconds))


class ReviewLeaseLostError(ReviewServiceError):
    """Raised when an active review loses its concurrency lease ownership."""


class AIProviderModelUnavailableError(ReviewServiceError):
    """Raised when the configured AI model is unavailable or not found."""


class AIProviderTimeoutError(ReviewServiceError):
    """Raised when the AI provider request times out."""


class AIProviderResponseError(ReviewServiceError):
    """Raised when the AI provider fails or returns malformed output."""


class AIReviewProvider(ABC):
    """Provider interface allowing future AI backends without rewriting review logic."""

    @abstractmethod
    def generate_review(self, system_instruction: str, user_prompt: str) -> str:
        """Send review instructions and untrusted code prompt, returning raw text."""
