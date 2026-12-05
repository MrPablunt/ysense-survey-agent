from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Protocol

import httpx

from app.languages import language_name


class LLMClient(Protocol):
    async def complete(
        self,
        prompt: str,
        *,
        system: str | None = None,
        temperature: float = 0.7,
        max_tokens: int = 200,
    ) -> str: ...


@dataclass
class OpenAICompatLLM:
    """Minimal OpenAI-compatible chat client (works with any local or hosted endpoint)."""

    base_url: str
    model: str
    api_key: str | None = None
    timeout: float = 30.0

    @classmethod
    def from_env(cls) -> "OpenAICompatLLM":
        return cls(
            base_url=os.environ.get("YSENSE_LLM_BASE_URL", "http://localhost:11434/v1"),
            model=os.environ.get("YSENSE_LLM_MODEL", "qwen2.5:7b"),
            api_key=os.environ.get("YSENSE_LLM_API_KEY"),
        )

    async def complete(
        self,
        prompt: str,
        *,
        system: str | None = None,
        temperature: float = 0.7,
        max_tokens: int = 200,
    ) -> str:
        messages: list[dict[str, str]] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(f"{self.base_url.rstrip('/')}/chat/completions", json=payload, headers=headers)
            response.raise_for_status()
            data = response.json()
        choices = data.get("choices") or []
        if not choices:
            return ""
        return (choices[0].get("message") or {}).get("content", "").strip()


class NullLLM:
    """Offline fallback: returns an empty string instead of calling a model."""

    async def complete(
        self,
        prompt: str,
        *,
        system: str | None = None,
        temperature: float = 0.7,
        max_tokens: int = 200,
    ) -> str:
        return ""


def build_open_text_prompt(
    question_prompt: str,
    persona_summary: str,
    language: str,
) -> str:
    lang = language_name(language)
    return (
        f"Encuesta abierta. Pregunta: {question_prompt}\n"
        f"Idioma de la encuesta: {lang}. "
        f"Responde en {lang}, en 1-2 frases cortas, como una persona real. "
        f"No inventes ni menciones datos demográficos del panelista.\n"
        f"Perfil de referencia (solo estilo, no datos demográficos): {persona_summary}\n"
        f"Respuesta:"
    )
