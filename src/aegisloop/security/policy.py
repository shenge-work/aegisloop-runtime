"""Policy: scope/ownership admission first, risk grading second.

Admission answers "may this identity touch this tenant's resource at all". Risk
grading answers "does this tool call have to wait for a human". They are separate
decisions on purpose: a low-risk call must not pay for an approval round-trip, and
an approval must never widen the caller's scopes.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum

from aegisloop.security.identity import IdentityContext


class RiskLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class DecisionKind(StrEnum):
    ALLOW = "allow"
    APPROVE = "approve"
    DENY = "deny"


_RANK = {RiskLevel.LOW: 0, RiskLevel.MEDIUM: 1, RiskLevel.HIGH: 2}

DEFAULT_POLICY_VERSION = "bundle-v1"


@dataclass(frozen=True, slots=True)
class PolicyBundle:
    """A versioned, data-only policy: overrides by tool name, one approval threshold."""

    version: str = DEFAULT_POLICY_VERSION
    approval_threshold: RiskLevel = RiskLevel.HIGH
    default_risk: RiskLevel = RiskLevel.LOW
    overrides: Mapping[str, RiskLevel] = field(default_factory=dict)
    denied: frozenset[str] = frozenset()

    def risk_for(self, tool_name: str, declared: str = "low") -> RiskLevel:
        if tool_name in self.overrides:
            return self.overrides[tool_name]
        try:
            return RiskLevel(declared)
        except ValueError:
            return self.default_risk

    def decide(self, tool_name: str, declared: str = "low") -> tuple[DecisionKind, RiskLevel]:
        risk = self.risk_for(tool_name, declared)
        if tool_name in self.denied:
            return DecisionKind.DENY, risk
        if _RANK[risk] >= _RANK[self.approval_threshold]:
            return DecisionKind.APPROVE, risk
        return DecisionKind.ALLOW, risk


@dataclass(frozen=True, slots=True)
class PolicyDecision:
    kind: DecisionKind
    risk: RiskLevel
    reason: str = ""
    policy_version: str = DEFAULT_POLICY_VERSION


class DefaultPolicyEngine:
    """Default-deny scope and ownership policy, plus risk grading from a bundle."""

    def __init__(self, bundle: PolicyBundle | None = None) -> None:
        self._bundle = bundle or PolicyBundle()

    @property
    def bundle(self) -> PolicyBundle:
        return self._bundle

    def authorize(self, identity: IdentityContext, action: str, resource: dict) -> bool:
        required_scope = resource.get("required_scope")
        if not required_scope or required_scope not in identity.scopes:
            return False
        tenant_id = resource.get("tenant_id")
        user_id = resource.get("user_id")
        return bool(tenant_id and user_id and identity.owns(tenant_id, user_id) and action)

    def assess(
        self,
        identity: IdentityContext,
        action: str,
        resource: dict,
        *,
        tool_name: str = "",
        declared_risk: str = "low",
    ) -> PolicyDecision:
        if not self.authorize(identity, action, resource):
            return PolicyDecision(
                kind=DecisionKind.DENY,
                risk=RiskLevel.HIGH,
                reason="scope or ownership denied",
                policy_version=self._bundle.version,
            )
        kind, risk = self._bundle.decide(tool_name, declared_risk)
        reason = {
            DecisionKind.ALLOW: "within scope and below the approval threshold",
            DecisionKind.APPROVE: f"risk {risk.value} requires human approval",
            DecisionKind.DENY: "denied by the policy bundle",
        }[kind]
        return PolicyDecision(
            kind=kind, risk=risk, reason=reason, policy_version=self._bundle.version
        )


__all__ = [
    "DEFAULT_POLICY_VERSION",
    "DecisionKind",
    "DefaultPolicyEngine",
    "PolicyBundle",
    "PolicyDecision",
    "RiskLevel",
]
