"""Budget limits read from committed state, checked before each costly step.

Budgets are not policy hints: a task that exceeds them must stop issuing model or
tool calls. The check lives in the domain so the core loop and any external runner
apply the same rule.
"""

from aegisloop.domain.errors import BudgetExhausted
from aegisloop.domain.reducer import TaskState


def ensure_model_budget(state: TaskState) -> None:
    limit = _limit(state, "max_tokens")
    if limit is not None and state.tokens_used >= limit:
        raise BudgetExhausted("max_tokens", limit=limit, used=state.tokens_used)


def ensure_tool_budget(state: TaskState) -> None:
    limit = _limit(state, "max_tool_calls")
    if limit is not None and state.tool_calls_used >= limit:
        raise BudgetExhausted("max_tool_calls", limit=limit, used=state.tool_calls_used)


def _limit(state: TaskState, key: str) -> int | None:
    value = state.budget.get(key)
    if value is None:
        return None
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return None
