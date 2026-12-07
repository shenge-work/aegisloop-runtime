class DomainError(Exception):
    """Base class for expected domain failures."""


class InvalidTransition(DomainError):
    pass


class ResourceNotFound(DomainError):
    pass


class Conflict(DomainError):
    pass


class Forbidden(DomainError):
    pass


class QueueSaturated(DomainError):
    """The control plane has no free task slot right now; retry later."""

    def __init__(self, *, limit: int, used: int) -> None:
        super().__init__(f"worker inflight limit reached: used {used} of {limit}")
        self.limit = limit
        self.used = used

    @property
    def code(self) -> str:
        return "QUEUE_SATURATED"


class StaleFencingToken(DomainError):
    pass


class StepTimeout(DomainError):
    """One model or tool step exceeded its deadline inside a live lease."""


class TaskCancelled(DomainError):
    """A worker stopped because the task entered CANCELING."""


class BudgetExhausted(DomainError):
    """A task reached a declared model-token or tool-call budget."""

    def __init__(self, limit_name: str, *, limit: int, used: int) -> None:
        super().__init__(f"{limit_name} budget exhausted: used {used} of {limit}")
        self.limit_name = limit_name
        self.limit = limit
        self.used = used

    @property
    def code(self) -> str:
        return "BUDGET_EXHAUSTED"


class ReconcileRequired(DomainError):
    """A non-retryable call lost its outcome; a human or a reconciler must decide."""


class ToolInputError(DomainError):
    """The caller supplied an invalid tool argument that the model can correct.

    Unlike a generic runtime failure this is a self-correctable input problem: the
    error carries a stable code, a human-readable reason, the expected format and
    (where relevant) the currently valid references. The execution layer commits it
    as a failed tool result the model can read on its next step, instead of failing
    the whole task.
    """

    def __init__(
        self,
        code: str,
        message: str,
        *,
        expected_format: str = "",
        details: dict[str, object] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.expected_format = expected_format
        self.details: dict[str, object] = dict(details or {})

    def to_payload(self) -> dict[str, object]:
        return {
            "code": self.code,
            "message": self.message,
            "expected_format": self.expected_format,
            "details": self.details,
        }
