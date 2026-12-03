"""Optional external reranker.

The selector enforces the 3-second timeout, no-retry and cooldown. This adapter
only speaks to a single HTTP endpoint; without both URL and key it stays unavailable.
Contract: POST {"query": str, "candidates": [{id, version, description, score}]}
and return {"ranking": [{"id": str, "score": number}]}.
"""

import httpx

from aegisloop.skills.loader import SkillSelection


class HttpSkillReranker:
    def __init__(
        self,
        *,
        url: str,
        api_key: str,
        timeout_seconds: float = 3.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._url = url
        self._api_key = api_key
        self._timeout = timeout_seconds
        self._transport = transport
        self.available = bool(url and api_key)

    async def rerank(self, query: str, candidates: list[SkillSelection]) -> dict[str, float] | None:
        if not self.available:
            return None
        payload = {
            "query": query,
            "candidates": [
                {
                    "id": item.manifest.id,
                    "version": item.manifest.version,
                    "description": item.manifest.description,
                    "score": item.score,
                }
                for item in candidates
            ],
        }
        async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport) as client:
            response = await client.post(
                self._url,
                headers={"Authorization": f"Bearer {self._api_key}"},
                json=payload,
            )
            response.raise_for_status()
            body = response.json()
        ranking = body.get("ranking") if isinstance(body, dict) else None
        if not isinstance(ranking, list):
            return None
        result: dict[str, float] = {}
        for item in ranking:
            if not isinstance(item, dict):
                continue
            skill_id = str(item.get("id") or "")
            score = item.get("score")
            if skill_id and isinstance(score, (int, float)):
                result[skill_id] = float(score)
        return result or None


__all__ = ["HttpSkillReranker"]
