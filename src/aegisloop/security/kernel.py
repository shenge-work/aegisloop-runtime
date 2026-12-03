"""KernelContext: the single envelope every entry point accepts.

Identity used to travel as bare `IdentityContext`; tracing and request correlation
were added ad hoc. KernelContext keeps both, and subclasses the identity type so
existing service signatures stay valid while nothing is tempted to rebuild identity
from request payloads.
"""

from dataclasses import dataclass, replace
from uuid import uuid4

from aegisloop.security.identity import IdentityContext


@dataclass(frozen=True, slots=True)
class KernelContext(IdentityContext):
    trace_id: str = ""
    request_id: str = ""

    @classmethod
    def from_identity(
        cls,
        identity: IdentityContext,
        *,
        trace_id: str | None = None,
        request_id: str | None = None,
    ) -> "KernelContext":
        return cls(
            subject=identity.subject,
            tenant_id=identity.tenant_id,
            user_id=identity.user_id,
            scopes=identity.scopes,
            session_id=identity.session_id,
            policy_version=identity.policy_version,
            roles=identity.roles,
            trace_id=trace_id or uuid4().hex,
            request_id=request_id or uuid4().hex,
        )

    def with_trace(self, trace_id: str) -> "KernelContext":
        return replace(self, trace_id=trace_id or uuid4().hex)


__all__ = ["KernelContext"]
