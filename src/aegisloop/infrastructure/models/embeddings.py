"""Embedding providers for long-term memory.

Two implementations, on purpose:

- ``hash-v1`` is deterministic and free. It is lexical, not semantic: it hashes
  word and CJK character-bigram features into a fixed number of buckets. It exists
  so tests and local demos never depend on a network call.
- ``openai-compatible`` calls ``POST {base_url}/embeddings`` and is the only one
  allowed to claim semantic recall.

The memory table stores the model name with every row, so switching providers
cannot silently mix vector spaces.
"""

import hashlib
import math
import re
from typing import Any

import httpx

from aegisloop.memory.store import MemoryUnavailable

HASH_MODEL = "hash-v1"
_TOKEN = re.compile(r"[a-z0-9]+")
_CJK = re.compile(r"[\u4e00-\u9fff]")


def _features(text: str) -> list[str]:
    lowered = text.lower()
    words = _TOKEN.findall(lowered)
    cjk = _CJK.findall(lowered)
    features: list[str] = words
    features.extend(f"cjk:{char}" for char in cjk)
    features.extend(f"cjk:{left}{right}" for left, right in zip(cjk, cjk[1:], strict=False))
    return features or ["empty"]


class HashEmbeddingProvider:
    """Deterministic lexical embedding; useful for tests, never for quality claims."""

    def __init__(self, *, dim: int = 64) -> None:
        if dim < 8:
            raise ValueError("hash embedding dimension must be at least 8")
        self.model = HASH_MODEL
        self.dim = dim

    def embed(self, text: str) -> tuple[float, ...]:
        vector = [0.0] * self.dim
        for feature in _features(text):
            digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
            index = int.from_bytes(digest[:4], "big") % self.dim
            sign = 1.0 if digest[4] & 1 else -1.0
            vector[index] += sign
        norm = math.sqrt(sum(value * value for value in vector))
        if norm == 0:
            return tuple(vector)
        return tuple(value / norm for value in vector)


class OpenAICompatibleEmbeddingProvider:
    """Embeddings from the same OpenAI-compatible relay used for chat."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        dim: int,
        timeout_seconds: float = 30.0,
        proxy: str | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._api_key = api_key
        self.model = model
        self.dim = dim
        self._timeout = timeout_seconds
        self._proxy = proxy

    async def embed(self, text: str) -> tuple[float, ...]:
        payload = {"model": self.model, "input": [text]}
        try:
            async with httpx.AsyncClient(timeout=self._timeout, proxy=self._proxy) as client:
                response = await client.post(
                    f"{self.base_url}/embeddings",
                    headers={"Authorization": f"Bearer {self._api_key}"},
                    json=payload,
                )
        except httpx.HTTPError as exc:
            raise MemoryUnavailable(f"embedding request failed: {exc}") from exc
        if response.status_code >= 400:
            raise MemoryUnavailable(
                f"embedding request rejected with {response.status_code}: {response.text[:200]}"
            )
        try:
            vector = response.json()["data"][0]["embedding"]
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise MemoryUnavailable("embedding response has no vector") from exc
        values = tuple(float(value) for value in vector)
        if len(values) != self.dim:
            raise MemoryUnavailable(
                f"embedding model {self.model!r} returned {len(values)} dimensions, "
                f"configured for {self.dim}"
            )
        return values


def build_embedding_provider(
    *,
    provider: str,
    model: str,
    dim: int,
    base_url: str | None,
    api_key: str | None,
    timeout_seconds: float = 30.0,
    proxy: str | None = None,
) -> Any:
    if provider == "hash":
        return HashEmbeddingProvider(dim=dim)
    if provider == "openai":
        if not base_url or not api_key:
            raise MemoryUnavailable(
                "EMBEDDING_PROVIDER=openai requires EMBEDDING_BASE_URL and EMBEDDING_API_KEY"
            )
        return OpenAICompatibleEmbeddingProvider(
            base_url=base_url,
            api_key=api_key,
            model=model,
            dim=dim,
            timeout_seconds=timeout_seconds,
            proxy=proxy,
        )
    raise MemoryUnavailable(f"unknown embedding provider {provider!r}")


__all__ = [
    "HASH_MODEL",
    "HashEmbeddingProvider",
    "OpenAICompatibleEmbeddingProvider",
    "build_embedding_provider",
]
