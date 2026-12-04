"""OpenAI-compatible chat adapter: AiHubMix, OpenRouter, vLLM and friends.

Only the chat-completions surface is used, so one adapter covers every relay that
speaks the OpenAI wire format. The adapter never decides what a model call means;
it returns the raw text plus usage so the caller can commit it as an event.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx

RETRY_STATUS = {429, 500, 502, 503, 504}


class ProviderError(RuntimeError):
    """A model call failed in a way the caller should record, not swallow."""

    def __init__(self, message: str, *, status: int | None = None, body: str = "") -> None:
        super().__init__(message)
        self.status = status
        self.body = body[:400]


class OpenAICompatibleProvider:
    """Minimal async client for `POST /chat/completions`.

    `transport` exists so tests can inject `httpx.MockTransport` without network.
    """

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        timeout: float = 90.0,
        max_retries: int = 2,
        temperature: float = 0.2,
        max_tokens: int | None = None,
        proxy: str | None = None,
        input_usd_per_million: float = 0.0,
        output_usd_per_million: float = 0.0,
        transport: httpx.AsyncBaseTransport | None = None,
        extra_body: dict[str, Any] | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self.max_retries = max_retries
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.proxy = proxy
        self.input_rate = input_usd_per_million
        self.output_rate = output_usd_per_million
        self._transport = transport
        # Provider-specific switches (e.g. Bailian's enable_thinking) that must
        # ride along with every request. Keep them explicit: a silent default
        # changes the cost and the scores of every benchmark cell.
        self.extra_body = dict(extra_body or {})
        self.last_usage: dict[str, Any] = {}
        self.last_model: str | None = None
        self.calls = 0

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self.base_url,
            timeout=self.timeout,
            transport=self._transport,
            proxy=self.proxy,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
        )

    async def list_models(self) -> list[str]:
        async with self._client() as client:
            response = await client.get("/models")
            if response.status_code >= 400:
                raise ProviderError(
                    f"model list failed with {response.status_code}",
                    status=response.status_code,
                    body=response.text,
                )
            data = response.json()
            return [item.get("id", "") for item in data.get("data", [])]

    def _messages(self, request: dict[str, Any]) -> list[dict[str, str]]:
        if isinstance(request.get("messages"), list):
            return request["messages"]
        harness = request.get("harness_version") or "unknown-harness"
        system = (
            "You are an agent inside a governed runtime. Answer only from the goal and "
            "the tools you were given. State what you did, then stop. "
            f"harness={harness}"
        )
        goal = request.get("goal") or ""
        step = request.get("step", 1)
        user = f"Goal:\n{goal}\n\nStep {step}. Produce the next concrete result."
        return [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]

    async def invoke(self, request: dict[str, Any]) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": self._messages(request),
            "stream": False,
        }
        if self.temperature is not None:
            payload["temperature"] = self.temperature
        if self.max_tokens:
            payload["max_tokens"] = self.max_tokens
        if self.extra_body:
            payload.update(self.extra_body)

        started = time.perf_counter()
        async with self._client() as client:
            for attempt in range(self.max_retries + 1):
                try:
                    response = await client.post("/chat/completions", json=payload)
                except httpx.HTTPError as exc:
                    if attempt < self.max_retries:
                        await asyncio.sleep(2**attempt)
                        continue
                    raise ProviderError(f"transport error: {type(exc).__name__}: {exc}") from exc

                if response.status_code in RETRY_STATUS and attempt < self.max_retries:
                    # "free model quota reached" is an exhausted allowance, not a
                    # per-minute burst: retrying only burns time inside the window.
                    body_lower = response.text.lower()
                    if "free model quota" in body_lower or "insufficient_user_quota" in body_lower:
                        raise ProviderError(
                            "free quota exhausted",
                            status=response.status_code,
                            body=response.text,
                        )
                    # Free tiers rate-limit by the minute; a short backoff would just
                    # burn the remaining retries inside the same window.
                    backoff = 10 if response.status_code == 429 else 2**attempt
                    await asyncio.sleep(backoff)
                    continue
                if response.status_code >= 400:
                    raise ProviderError(
                        f"chat completion failed with {response.status_code}",
                        status=response.status_code,
                        body=response.text,
                    )

                data = response.json()
                self.calls += 1
                self.last_model = str(data.get("model") or self.model)
                choices = data.get("choices") or []
                if not choices:
                    raise ProviderError(
                        "response has no choices", status=200, body=response.text[:200]
                    )
                choice = choices[0]
                message = choice.get("message") or {}
                content = message.get("content") or ""
                reasoning = message.get("reasoning_content") or ""
                # Some relays put a thinking model's output only in reasoning_content.
                text = content or reasoning
                usage = _priced_usage(data.get("usage") or {}, self.input_rate, self.output_rate)
                self.last_usage = usage
                return {
                    "type": "final_answer",
                    "content": text,
                    "reasoning_only": bool(not content and reasoning),
                    "model": data.get("model", self.model),
                    "finish_reason": choice.get("finish_reason"),
                    "usage": usage,
                    "latency_ms": round((time.perf_counter() - started) * 1000, 1),
                }

        raise ProviderError("retry loop exited without a response")


def _priced_usage(raw: dict[str, Any], input_rate: float, output_rate: float) -> dict[str, Any]:
    usage = dict(raw)
    input_tokens = int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
    output_tokens = int(usage.get("completion_tokens") or usage.get("output_tokens") or 0)
    if "total_tokens" not in usage:
        usage["total_tokens"] = input_tokens + output_tokens
    usage["input_tokens"] = input_tokens
    usage["output_tokens"] = output_tokens
    if input_rate or output_rate:
        usage["cost_micros"] = round(input_tokens * input_rate + output_tokens * output_rate)
    return usage
