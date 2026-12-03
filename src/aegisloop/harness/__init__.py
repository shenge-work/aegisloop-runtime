"""L2 harness: the pieces that turn a model-call loop into plan-act-observe.

The runtime owns facts; the harness owns prompting. Everything here is pure or
side-effect free until a tool is dispatched through the governed gateway.
"""

from aegisloop.harness.context import (
    ContextBuilder,
    ToolBinding,
    TranscriptItem,
    transcript_from_events,
)
from aegisloop.harness.dispatcher import DispatchResult, ToolDispatcher, bindings_from_registry
from aegisloop.harness.planner import Command, Planner

__all__ = [
    "Command",
    "ContextBuilder",
    "DispatchResult",
    "Planner",
    "ToolBinding",
    "ToolDispatcher",
    "TranscriptItem",
    "bindings_from_registry",
    "transcript_from_events",
]
