# Architecture and execution semantics

AegisLoop Runtime is independently implemented. Agno, LangGraph and Temporal are design references, not runtime dependencies. General infrastructure—PostgreSQL, pgvector, S3/MinIO, OIDC/JWT, MCP SDKs, model SDKs and OpenTelemetry—is allowed.

## Source of truth

`task_events` is append-only and keyed by `(task_id, event_seq)`. A checkpoint stores the state at a committed sequence and exists only to reduce replay time. Recovery reads committed model output, tool results and approvals instead of calling those side effects again.

A planner must record a new command before executing it. Otherwise a crash between deciding and recording a tool call can make recovery choose a different trajectory.

## State separation

- **Task:** the user-visible long-running objective and its final status.
- **Attempt:** one execution lease with its owner, expiry, retry count and fencing token.
- **Step:** a model, tool, memory or approval operation within the task.

A stale worker must fail the fencing-token check when submitting events, checkpoints or tool results. A client reconnect only replays the event stream; it is not Worker recovery.

## Side-effect semantics

Execution is at-least-once. A logical tool operation uses a stable key derived from tenant, task, step sequence and operation name. The attempt number is deliberately excluded.

The invocation record stores a canonical request hash. Reusing a key with different arguments is rejected. If a downstream system cannot deduplicate or query the result, the runtime enters reconciliation; it does not claim exactly-once delivery.

## Evaluation boundary

Braintrust stores datasets, experiments, scores and comparison traces, while the independent runner invokes the runtime and preserves raw evidence. Langfuse can replace Braintrust when all evaluation data must be self-hosted. Neither service becomes the task scheduler.

Real models evaluate planning, tool choice, context and memory quality. FakeModel and controlled tools evaluate event replay, lease takeover, authorization and duplicate side effects deterministically.

## Reference ideas

- [Temporal Workflow Execution](https://docs.temporal.io/workflow-execution): event history and replay.
- [LangGraph Durable Execution](https://docs.langchain.com/oss/python/langgraph/durable-execution) and [Persistence](https://docs.langchain.com/oss/python/langgraph/persistence): checkpoints and durable side-effect boundaries.
- [Deep Agents](https://github.com/langchain-ai/deepagents): context offload and progressive skill disclosure.
- [Agno Security](https://docs.agno.com/features/security-and-auth): explicit scope and user isolation.
- [Braintrust agent-trace analysis](https://docs.braintrust.dev/cookbook/recipes/HuggingFaceAgentTraces): model and harness slicing.

These references describe ideas, not copied module structures or external runtime dependencies.
