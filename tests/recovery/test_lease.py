from datetime import UTC, datetime, timedelta

import pytest

from aegisloop.domain.errors import StaleFencingToken
from aegisloop.execution.lease import Lease


def test_valid_lease_passes() -> None:
    now = datetime.now(UTC)
    lease = Lease("attempt-1", "worker-a", 3, now + timedelta(seconds=30))
    lease.verify("worker-a", 3, now)


def test_expired_lease_is_rejected() -> None:
    now = datetime.now(UTC)
    lease = Lease("attempt-1", "worker-a", 3, now - timedelta(seconds=1))
    with pytest.raises(StaleFencingToken):
        lease.verify("worker-a", 3, now)


def test_old_fencing_token_is_rejected() -> None:
    now = datetime.now(UTC)
    lease = Lease("attempt-1", "worker-b", 4, now + timedelta(seconds=30))
    with pytest.raises(StaleFencingToken):
        lease.verify("worker-a", 3, now)
