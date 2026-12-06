from __future__ import annotations

import os
from dataclasses import dataclass, field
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
    _client: httpx.AsyncClient | None = field(default=None, init=False, repr=False)

    @classmethod
    def from_env(cls) -> "OpenAICompatLLM":
        return cls(
            base_url=os.environ.get("YSENSE_LLM_BASE_URL", "http://localhost:11434/v1"),
            model=os.environ.get("YSENSE_LLM_MODEL", "qwen2.5:3b"),
            api_key=os.environ.get("YSENSE_LLM_API_KEY"),
        )

    async def _http(self) -> httpx.AsyncClient:
        """One client for the whole run: a new connection per request is slow."""
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=self.timeout)
        return self._client

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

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
        url = f"{self.base_url.rstrip('/')}/chat/completions"
        client = await self._http()
        try:
            response = await client.post(url, json=payload, headers=headers)
        except httpx.TransportError:
            await self.aclose()
            client = await self._http()
            response = await client.post(url, json=payload, headers=headers)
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


async def close_llm(llm: LLMClient | None) -> None:
    """Release the connections of a client that keeps them open."""
    closer = getattr(llm, "aclose", None)
    if closer is None:
        return
    try:
        await closer()
    except Exception:
        pass


def build_open_text_prompt(
    question_prompt: str,
    persona_summary: str,
    language: str,
    minimum_words: int = 8,
) -> str:
    lang = language_name(language)
    return (
        f"Encuesta abierta. Pregunta: {question_prompt}\n"
        f"Idioma de la encuesta: {lang}. "
        f"Responde en {lang}, en 1-2 frases cortas de al menos {minimum_words} palabras, "
        f"como una persona real. "
        f"No inventes ni menciones datos demográficos del panelista.\n"
        f"Perfil de referencia (solo estilo, no datos demográficos): {persona_summary}\n"
        f"Respuesta:"
    )


def build_choice_prompt(
    question_prompt: str,
    options: list[str],
    persona_summary: str,
    language: str,
    multiple: bool = False,
) -> str:
    """Ask the model to pick the option(s) a real panelist would choose."""
    lang = language_name(language)
    listed = "\n".join(f"- {option}" for option in options)
    count = (
        "Elige una sola opción."
        if not multiple
        else "Elige entre una y tres opciones."
    )
    return (
        f"Encuesta de opción múltiple. Pregunta: {question_prompt}\n"
        f"Opciones:\n{listed}\n"
        f"{count} Responde solo con el texto exacto de la opción elegida, "
        f"en {lang}, sin explicaciones.\n"
        f"Perfil de referencia (solo estilo, no datos demográficos): {persona_summary}\n"
        f"Opción:"
    )
