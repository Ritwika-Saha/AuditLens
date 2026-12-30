"""Unified async LLM client supporting Google Gemini and OpenAI GPT-4o."""

from __future__ import annotations

import base64
import json
import logging
import re
from typing import Any

import httpx

from app.config import Settings, get_settings

logger = logging.getLogger(__name__)


def _extract_json(text: str) -> Any:
    """Parse JSON from raw model output, tolerating fenced markdown blocks."""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        # Attempt to locate the first JSON object or array in the output
        match = re.search(r"(\{[\s\S]*\}|\[[\s\S]*\])", cleaned)
        if match:
            return json.loads(match.group(1))
        raise


class LLMClient:
    """Thin async wrapper around Gemini and OpenAI APIs with vision support."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.last_error: str | None = None

    @property
    def provider(self) -> str:
        return self.settings.active_llm_provider

    @property
    def is_available(self) -> bool:
        return self.provider != "none"

    async def generate_json(
        self,
        system_prompt: str,
        user_prompt: str,
        image_bytes: bytes | None = None,
        image_mime_type: str = "image/png",
        temperature: float = 0.2,
    ) -> Any | None:
        """Generate structured JSON from the configured LLM, or return None on fallback."""
        self.last_error = None
        provider = self.provider
        if provider == "none":
            return None

        try:
            if provider == "gemini":
                return await self._call_gemini(
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    image_bytes=image_bytes,
                    image_mime_type=image_mime_type,
                    temperature=temperature,
                )
            if provider == "openai":
                return await self._call_openai(
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    image_bytes=image_bytes,
                    image_mime_type=image_mime_type,
                    temperature=temperature,
                )
        except httpx.HTTPStatusError as exc:
            status_code = exc.response.status_code if exc.response is not None else "HTTP error"
            self.last_error = f"{provider} API returned {status_code}"
            logger.warning("LLM call (%s) failed (%s), using deterministic fallback", provider, status_code)
            return None
        except Exception as exc:  # noqa: BLE001
            self.last_error = str(exc)
            logger.warning("LLM call (%s) failed, using deterministic fallback: %s", provider, exc)
            return None
        return None

    async def _call_gemini(
        self,
        system_prompt: str,
        user_prompt: str,
        image_bytes: bytes | None,
        image_mime_type: str,
        temperature: float,
    ) -> Any:
        model = self.settings.gemini_model
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{model}:generateContent"
        )
        headers = {
            "x-goog-api-key": self.settings.gemini_api_key,
            "Content-Type": "application/json",
        }

        parts: list[dict[str, Any]] = [{"text": user_prompt}]
        if image_bytes:
            parts.append(
                {
                    "inline_data": {
                        "mime_type": image_mime_type,
                        "data": base64.b64encode(image_bytes).decode("ascii"),
                    }
                }
            )

        payload: dict[str, Any] = {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {
                "temperature": temperature,
                "responseMimeType": "application/json",
            },
        }

        async with httpx.AsyncClient(timeout=self.settings.llm_timeout_seconds) as client:
            resp = await client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()

        candidates = data.get("candidates") or []
        if not candidates:
            raise ValueError("Gemini returned no candidates")
        text_parts = candidates[0].get("content", {}).get("parts", [])
        raw_text = "".join(part.get("text", "") for part in text_parts)
        return _extract_json(raw_text)

    async def _call_openai(
        self,
        system_prompt: str,
        user_prompt: str,
        image_bytes: bytes | None,
        image_mime_type: str,
        temperature: float,
    ) -> Any:
        url = "https://api.openai.com/v1/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.settings.openai_api_key}",
            "Content-Type": "application/json",
        }

        user_content: list[dict[str, Any]] | str
        if image_bytes:
            b64 = base64.b64encode(image_bytes).decode("ascii")
            user_content = [
                {"type": "text", "text": user_prompt},
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:{image_mime_type};base64,{b64}"},
                },
            ]
        else:
            user_content = user_prompt

        payload = {
            "model": self.settings.openai_model,
            "temperature": temperature,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
            ],
        }

        async with httpx.AsyncClient(timeout=self.settings.llm_timeout_seconds) as client:
            resp = await client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()

        raw_text = data["choices"][0]["message"]["content"]
        return _extract_json(raw_text)
