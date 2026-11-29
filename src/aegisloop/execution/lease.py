from dataclasses import dataclass
from datetime import datetime

from aegisloop.domain.errors import StaleFencingToken


@dataclass(frozen=True, slots=True)
class Lease:
    attempt_id: str
    owner: str
    fencing_token: int
    expires_at: datetime

    def verify(self, owner: str, fencing_token: int, now: datetime) -> None:
        if self.owner != owner or self.fencing_token != fencing_token or now >= self.expires_at:
            raise StaleFencingToken("Lease owner, fencing token or expiry check failed")
