"""Expired lease recovery."""


class Reaper:
    async def reclaim_expired(self) -> int:
        raise NotImplementedError(
            "PostgreSQL lease recovery is implemented with the D2 queue adapter"
        )
