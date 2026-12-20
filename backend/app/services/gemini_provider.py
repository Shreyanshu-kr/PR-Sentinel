from typing import Any, Optional
from urllib.parse import quote

import httpx

from app.core.config import settings
from app.services.ai_provider import (
    AIProviderConfigError,
    AIProviderModelUnavailableError,
    AIProviderRateLimitError,
    AIProviderResponseError,
    AIProviderTimeoutError,
    AIReviewProvider,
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
    ) -> None:
        self._api_key = api_key if api_key is not None else settings.gemini_api_key
        self._model = (model if model is not None else settings.gemini_model).strip()
        self._base_url = (
            base_url if base_url is not None else settings.gemini_api_base_url
        ).rstrip("/")
        self._timeout = timeout if timeout is not None else settings.ai_request_timeout
        self._client = client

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

        try:
            response = active_client.post(endpoint, headers=headers, json=payload)
        except httpx.TimeoutException as exc:
            raise AIProviderTimeoutError(
                "The AI review request timed out. Please try again."
            ) from exc
        except httpx.HTTPError as exc:
            raise AIProviderResponseError(
                "Unable to communicate with the Gemini API right now."
            ) from exc
        finally:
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
