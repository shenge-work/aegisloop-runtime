import json

import httpx
import pytest

from aegisloop.infrastructure.models.openai_compat import (
    OpenAICompatibleProvider,
    ProviderError,
)


def _ok(body: str = "pong", model: str = "test-model") -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "model": model,
            "choices": [{"message": {"content": body}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7},
        },
    )


@pytest.mark.asyncio
async def test_invoke_maps_chat_completion_and_sends_bearer_token():
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = json.loads(request.content)
        return _ok()

    provider = OpenAICompatibleProvider(
        base_url="https://relay.example/v1",
        api_key="test-key",
        model="deepseek-v4.1-flash-1017",
        transport=httpx.MockTransport(handler),
    )
    result = await provider.invoke({"goal": "ping", "step": 2, "harness_version": "h2"})

    assert result["content"] == "pong"
    assert result["usage"]["total_tokens"] == 7
    assert result["latency_ms"] >= 0
    assert str(seen["url"]).endswith("/v1/chat/completions")
    assert seen["auth"] == "Bearer test-key"
    body = seen["body"]
    assert body["model"] == "deepseek-v4.1-flash-1017"
    assert body["messages"][0]["role"] == "system"
    assert "Step 2" in body["messages"][1]["content"]


@pytest.mark.asyncio
async def test_retries_once_on_503_then_succeeds(monkeypatch):
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(503, text="busy") if calls["n"] == 1 else _ok()

    import aegisloop.infrastructure.models.openai_compat as module

    async def no_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr(module.asyncio, "sleep", no_sleep)
    provider = OpenAICompatibleProvider(
        base_url="https://relay.example/v1",
        api_key="test-key",
        model="m",
        max_retries=1,
        transport=httpx.MockTransport(handler),
    )
    result = await provider.invoke({"goal": "ping"})
    assert result["content"] == "pong"
    assert calls["n"] == 2


@pytest.mark.asyncio
async def test_client_error_is_raised_as_provider_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": "bad key"}})

    provider = OpenAICompatibleProvider(
        base_url="https://relay.example/v1",
        api_key="wrong",
        model="m",
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(ProviderError) as excinfo:
        await provider.invoke({"goal": "ping"})
    assert excinfo.value.status == 401
    assert "bad key" in excinfo.value.body


@pytest.mark.asyncio
async def test_list_models_returns_ids():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/models")
        return httpx.Response(200, json={"data": [{"id": "a"}, {"id": "b"}]})

    provider = OpenAICompatibleProvider(
        base_url="https://relay.example/v1",
        api_key="k",
        model="m",
        transport=httpx.MockTransport(handler),
    )
    assert await provider.list_models() == ["a", "b"]
