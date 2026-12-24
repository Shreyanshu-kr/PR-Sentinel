import logging
from typing import Any, Optional
from urllib.parse import quote

import httpx

logger = logging.getLogger(__name__)

from app.core.config import settings
from app.security.rate_limiter import GEMINI_DAILY_BUDGET_KEY, LeaseGuard
from app.security.store import SecurityStore
from app.services.ai_provider import (
    AIProviderConfigError,
    AIProviderModelUnavailableError,
    AIProviderRateLimitError,
    AIProviderResponseError,
    AIProviderTimeoutError,
    AIReviewProvider,
    GeminiBudgetExceeded,
    ReviewLeaseLostError,
)

# JSON schema passed to Gemini to enforce structured review output
_GEMINI_RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "summary": {"type": "STRING"},
        "overall_status": {
            "type": "STRING",
            "enum": ["passed", "needs_attention"],
        },
        "findings": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "title": {"type": "STRING"},
                    "description": {"type": "STRING"},
                    "severity": {
                        "type": "STRING",
                        "enum": ["critical", "high", "medium", "low"],
                    },
                    "confidence": {
                        "type": "STRING",
                        "enum": ["high", "medium", "low"],
                    },
                    "category": {
                        "type": "STRING",
                        "enum": ["bug", "security", "performance", "code_quality"],
                    },
                    "file_path": {"type": "STRING"},
                    "line_number": {"type": "INTEGER", "nullable": True},
                    "evidence": {"type": "STRING"},
                    "suggestion": {"type": "STRING"},
                },
                "required": [
                    "title",
                    "description",
                    "severity",
                    "confidence",
                    "category",
                    "file_path",
                    "evidence",
                    "suggestion",
                ],
            },
        },
    },
    "required": ["summary", "overall_status", "findings"],
}


class GeminiReviewProvider(AIReviewProvider):
    """Google Gemini REST API implementation of AIReviewProvider."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: Optional[float] = None,
        client: Optional[httpx.Client] = None,
        security_store: Optional[SecurityStore] = None,
        daily_budget_limit: Optional[int] = None,
        lease_guard: Optional[LeaseGuard] = None,
    ) -> None:
        self._api_key = api_key if api_key is not None else settings.gemini_api_key
        self._model = (model if model is not None else settings.gemini_model).strip()
        self._base_url = (
            base_url if base_url is not None else settings.gemini_api_base_url
        ).rstrip("/")
        self._timeout = timeout if timeout is not None else settings.ai_request_timeout
        self._client = client
        self._security_store = security_store
        self._daily_budget_limit = (
            daily_budget_limit
            if daily_budget_limit is not None
            else settings.daily_gemini_call_budget
        )
        self._lease_guard = lease_guard

    def generate_review(self, system_instruction: str, user_prompt: str) -> str:
        if not self._api_key:
            raise AIProviderConfigError(
                "Gemini API key is not configured. Set GEMINI_API_KEY in backend/.env."
            )
        if not self._model:
            raise AIProviderConfigError(
                "Gemini model is not configured. Set GEMINI_MODEL in backend/.env."
            )

        endpoint = (
            f"{self._base_url}/models/{quote(self._model, safe='')}:generateContent"
        )
        # Pass the API key via HTTP header rather than URL query parameter so it
        # never leaks into URL logs or tracebacks.
        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": self._api_key,
        }
        payload: dict[str, Any] = {
            "systemInstruction": {
                "parts": [{"text": system_instruction}],
            },
            "contents": [
                {
                    "role": "user",
                    "parts": [{"text": user_prompt}],
                }
            ],
            "generationConfig": {
                "temperature": 0.1,
                "responseMimeType": "application/json",
                "responseSchema": _GEMINI_RESPONSE_SCHEMA,
            },
        }

        own_client = self._client is None
        active_client = self._client or httpx.Client(timeout=self._timeout)

        reservation_id: Optional[str] = None
        dispatch_started = False

        def _mark_dispatched() -> None:
            nonlocal dispatch_started
            dispatch_started = True

        try:
            # 1. Fast-fail before building/reserving if lease ownership is already lost.
            if self._lease_guard is not None and self._lease_guard.is_lost():
                raise ReviewLeaseLostError(
                    "Review execution stopped because concurrency lease ownership was lost."
                )

            # 2. Build and validate the outbound HTTP request BEFORE reserving budget
            # so local serialization/validation errors never consume budget units.
            http_request = active_client.build_request(
                "POST",
                endpoint,
                headers=headers,
                json=payload,
            )

            # 3. Reserve one Gemini budget unit OUTSIDE the guard lock so store I/O
            # never blocks lease-loss notification.
            if self._security_store is not None:
                reservation_result = self._security_store.reserve_gemini_budget(
                    key=GEMINI_DAILY_BUDGET_KEY,
                    limit=self._daily_budget_limit,
                )
                if not reservation_result.allowed or reservation_result.reservation is None:
                    raise GeminiBudgetExceeded(
                        "Global daily Gemini API call budget exceeded. "
                        "Please try again after UTC midnight.",
                        retry_after_seconds=reservation_result.retry_after_seconds,
                    )
                reservation_id = reservation_result.reservation.reservation_id

            # 4 & 5. Atomically check lease ownership and commit dispatch_started = True
            # inside the guard lock. If lease loss won the lock first, dispatch_started
            # stays False and finally refunds the unused reservation exactly once.
            if self._lease_guard is not None:
                if not self._lease_guard.authorize_dispatch(on_authorized=_mark_dispatched):
                    raise ReviewLeaseLostError(
                        "Review execution stopped because concurrency lease ownership was lost."
                    )
            else:
                dispatch_started = True

            # 8. Network I/O executes OUTSIDE the guard lock.
            # Once dispatch is authorized, any timeout, ambiguous transport error, or
            # HTTP 4xx/5xx response is treated conservatively as consumed budget.
            response = active_client.send(http_request)
        except (GeminiBudgetExceeded, ReviewLeaseLostError):
            raise
        except httpx.TimeoutException as exc:
            raise AIProviderTimeoutError(
                "The AI review request timed out. Please try again."
            ) from exc
        except httpx.HTTPError as exc:
            raise AIProviderResponseError(
                "Unable to communicate with the Gemini API right now."
            ) from exc
        finally:
            if reservation_id is not None and self._security_store is not None:
                if dispatch_started:
                    try:
                        self._security_store.settle_gemini_budget(reservation_id)
                    except Exception:
                        # Keep the reservation conservatively counted as RESERVED;
                        # never mask the Gemini response or original provider exception.
                        logger.warning(
                            "Failed to settle Gemini budget reservation; "
                            "unit remains conservatively reserved."
                        )
                else:
                    try:
                        self._security_store.refund_gemini_budget(reservation_id)
                    except Exception:
                        # Never mask the original pre-dispatch exception or decrement unsafely.
                        logger.warning(
                            "Failed to refund pre-dispatch Gemini budget reservation; "
                            "unit remains conservatively reserved."
                        )
            if own_client:
                active_client.close()

        if response.status_code >= 400:
            self._handle_error_response(response)

        try:
            body = response.json()
        except ValueError as exc:
            raise AIProviderResponseError(
                "Gemini API returned an invalid JSON envelope."
            ) from exc

        return self._extract_text(body)

    def _handle_error_response(self, response: httpx.Response) -> None:
        status = response.status_code
        lower_text = response.text.lower()

        if status == 429 or "resource_exhausted" in lower_text or "quota" in lower_text:
            raise AIProviderRateLimitError(
                "Gemini API rate limit or quota exceeded. Please wait and try again."
            )
        if status == 404 or (
            "model" in lower_text and ("not found" in lower_text or "not supported" in lower_text)
        ):
            raise AIProviderModelUnavailableError(
                f"Configured Gemini model '{self._model}' is unavailable or not supported."
            )
        if status in {401, 403}:
            raise AIProviderConfigError(
                "Gemini API authentication failed. Verify GEMINI_API_KEY in backend/.env."
            )
        if status == 503:
            raise AIProviderModelUnavailableError(
                "The Gemini service is temporarily unavailable. Please try again shortly."
            )

        raise AIProviderResponseError(
            f"Gemini API returned an unexpected error (HTTP {status})."
        )

    @staticmethod
    def _extract_text(body: Any) -> str:
        if not isinstance(body, dict):
            raise AIProviderResponseError("Unexpected Gemini API response structure.")

        candidates = body.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            prompt_feedback = body.get("promptFeedback")
            if isinstance(prompt_feedback, dict) and prompt_feedback.get("blockReason"):
                raise AIProviderResponseError(
                    "Gemini could not review this input due to content restrictions."
                )
            raise AIProviderResponseError(
                "Gemini API returned no review candidates."
            )

        first = candidates[0]
        if not isinstance(first, dict):
            raise AIProviderResponseError("Malformed Gemini candidate response.")

        content = first.get("content")
        parts = content.get("parts") if isinstance(content, dict) else None
        if not isinstance(parts, list) or not parts:
            raise AIProviderResponseError(
                "Gemini API returned an empty review response."
            )

        text_chunks = [
            part["text"]
            for part in parts
            if isinstance(part, dict) and isinstance(part.get("text"), str)
        ]
        if not text_chunks:
            raise AIProviderResponseError(
                "Gemini API response did not contain review text."
            )

        return "".join(text_chunks)
