from __future__ import annotations

import httpx
import pytest

from app.llm import OpenAICompatLLM, close_llm


@pytest.mark.anyio
async def test_the_client_reuses_the_connection_between_requests() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"choices": [{"message": {"content": "hola"}}]})

    llm = OpenAICompatLLM(base_url="http://modelo.local/v1", model="m")
    llm._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))

    first = await llm.complete("primera")
    connection = llm._client
    second = await llm.complete("segunda")

    assert first == "hola"
    assert second == "hola"
    assert llm._client is connection
    assert len(requests) == 2
    await close_llm(llm)


@pytest.mark.anyio
async def test_a_closed_connection_is_replaced() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    llm = OpenAICompatLLM(base_url="http://modelo.local/v1", model="m")
    llm._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))

    await llm.complete("primera")
    await llm.aclose()

    assert llm._client is None
    await close_llm(llm)
