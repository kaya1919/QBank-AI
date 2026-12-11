"""Minimal Gemini REST client. Uses httpx directly and adds no SDK dependency."""

import asyncio
import base64
import logging
import re
import time
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

logger = logging.getLogger(__name__)

API_ROOT = "https://generativelanguage.googleapis.com/v1beta/models"
RETRYABLE_STATUS = {429, 500, 502, 503, 504}
MAX_ATTEMPTS = 3
KEY_CHECK_TTL_SECONDS = 300.0
_PLACEHOLDER_PREFIXES = ("PASTE_", "YOUR_", "REPLACE")


class GeneratorServiceError(RuntimeError):
    """A failure with a message that is safe and useful to show the user."""


@dataclass
class LLMResult:
    text: str
    input_tokens: int = 0
    cached_tokens: int = 0
    output_tokens: int = 0
    finish_reason: str = ""


class LLMClient(Protocol):
    model: str

    async def generate(
        self,
        *,
        prompt: str,
        system: str | None = None,
        schema: dict[str, Any] | None = None,
        max_output_tokens: int = 2048,
        temperature: float = 0.4,
        pdf_bytes: bytes | None = None,
        thinking_budget: int = 0,
        images: list[tuple[str, bytes]] | None = None,
    ) -> LLMResult: ...


def key_is_set(api_key: str | None) -> bool:
    return bool(api_key) and not str(api_key).upper().startswith(_PLACEHOLDER_PREFIXES)


def _error_message(response: httpx.Response) -> str:
    try:
        detail = response.json().get("error", {})
    except (ValueError, AttributeError):
        detail = {}
    message = str(detail.get("message") or f"Gemini returned HTTP {response.status_code}.")
    if "API key" in message or "API_KEY" in str(detail):
        return "Google rejected GOOGLE_API_KEY. Check the key in .env and restart the API."
    return message


def _retry_delay(response: httpx.Response, attempt: int) -> float:
    match = re.search(r'"retryDelay":\s*"(\d+)', response.text)
    if match:
        return min(float(match.group(1)), 20.0)
    return 2.0 * (attempt + 1)


class GeminiClient:
    def __init__(self, api_key: str, model: str, timeout: float = 240.0) -> None:
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    async def generate(
        self,
        *,
        prompt: str,
        system: str | None = None,
        schema: dict[str, Any] | None = None,
        max_output_tokens: int = 2048,
        temperature: float = 0.4,
        pdf_bytes: bytes | None = None,
        thinking_budget: int = 0,
        images: list[tuple[str, bytes]] | None = None,
    ) -> LLMResult:
        """`images` are (name, PNG bytes) pairs: each goes in after a line "FIGURE name", before
        the prompt, which is the order Google recommends for images and text."""
        parts: list[dict[str, Any]] = []
        for name, png in images or []:
            parts.append({"text": f"FIGURE {name}"})
            parts.append(
                {
                    "inlineData": {
                        "mimeType": "image/png",
                        "data": base64.b64encode(png).decode("ascii"),
                    }
                }
            )
        if pdf_bytes:
            parts.append(
                {
                    "inlineData": {
                        "mimeType": "application/pdf",
                        "data": base64.b64encode(pdf_bytes).decode("ascii"),
                    }
                }
            )
        parts.append({"text": prompt})

        config: dict[str, Any] = {
            "temperature": temperature,
            "maxOutputTokens": max_output_tokens,
            # Thinking tokens are billed as output. In testing, authoring without them gave the
            # lowest cost per good question, because the answer check finds errors for less.
            # 0 turns thinking off; any other budget must be at least 512, or Gemini refuses
            # the whole request.
            "thinkingConfig": {
                "thinkingBudget": max(thinking_budget, 512) if thinking_budget > 0 else 0
            },
        }
        if schema:
            config["responseMimeType"] = "application/json"
            config["responseSchema"] = schema
        body: dict[str, Any] = {"contents": [{"parts": parts}], "generationConfig": config}
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}

        return self._parse(await self._post(body))

    async def _post(self, body: dict[str, Any]) -> dict[str, Any]:
        url = f"{API_ROOT}/{self.model}:generateContent"
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            for attempt in range(MAX_ATTEMPTS):
                try:
                    response = await client.post(
                        url, headers={"x-goog-api-key": self.api_key}, json=body
                    )
                except httpx.TimeoutException as exc:
                    if attempt + 1 == MAX_ATTEMPTS:
                        raise GeneratorServiceError(
                            "Gemini took too long to respond. Try fewer questions."
                        ) from exc
                    continue
                except httpx.RequestError as exc:
                    raise GeneratorServiceError(
                        "Gemini could not be reached. Check the internet connection."
                    ) from exc

                if response.is_success:
                    return response.json()
                if response.status_code in RETRYABLE_STATUS and attempt + 1 < MAX_ATTEMPTS:
                    delay = _retry_delay(response, attempt)
                    logger.info("Gemini returned %s; retrying", response.status_code)
                    await asyncio.sleep(delay)
                    continue
                if response.status_code == 429:
                    raise GeneratorServiceError(
                        "Gemini's rate limit was reached. Wait a minute and try again."
                    )
                raise GeneratorServiceError(_error_message(response))
        raise GeneratorServiceError("Gemini did not return a response.")

    @staticmethod
    def _parse(payload: dict[str, Any]) -> LLMResult:
        usage = payload.get("usageMetadata") or {}
        candidates = payload.get("candidates") or []
        if not candidates:
            reason = (payload.get("promptFeedback") or {}).get("blockReason", "unknown")
            raise GeneratorServiceError(f"Gemini returned no result (reason: {reason}).")
        candidate = candidates[0]
        parts = (candidate.get("content") or {}).get("parts") or []
        return LLMResult(
            text="".join(part.get("text", "") for part in parts if isinstance(part, dict)),
            input_tokens=int(usage.get("promptTokenCount") or 0),
            cached_tokens=int(usage.get("cachedContentTokenCount") or 0),
            output_tokens=int(usage.get("candidatesTokenCount") or 0)
            + int(usage.get("thoughtsTokenCount") or 0),
            finish_reason=str(candidate.get("finishReason") or ""),
        )


_key_check_cache: dict[tuple[str, str], tuple[float, tuple[bool, str]]] = {}


def check_gemini_access(api_key: str | None, model: str) -> tuple[bool, str]:
    """Ask Google whether the key and model work, using the free model-metadata endpoint."""
    if not key_is_set(api_key):
        return False, "Set GOOGLE_API_KEY in .env, then restart the API, to enable generation."
    cache_key = (str(api_key), model)
    cached = _key_check_cache.get(cache_key)
    if cached and time.monotonic() - cached[0] < KEY_CHECK_TTL_SECONDS:
        return cached[1]

    try:
        response = httpx.get(
            f"{API_ROOT}/{model}", headers={"x-goog-api-key": str(api_key)}, timeout=6.0
        )
    except httpx.RequestError:
        # Offline is not proof of a bad key, so do not block the user or cache this result.
        return True, f"Using {model}. Google could not be reached to confirm the key just now."

    if response.is_success:
        result = (True, f"Google Gemini is ready, using {model}.")
    elif response.status_code == 404:
        result = (False, f"Model {model} is not available. Check CBSE_TEXT_MODEL in .env.")
    elif response.status_code in {400, 401, 403}:
        result = (False, _error_message(response))
    else:
        return True, f"Using {model}. Google returned HTTP {response.status_code} on the check."
    _key_check_cache[cache_key] = (time.monotonic(), result)
    return result
