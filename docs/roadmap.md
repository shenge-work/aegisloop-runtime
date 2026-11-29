# Implementation roadmap

The roadmap contains ten effective development days plus two buffer days. The current commit is the scaffold before D1; completed items are limited to those marked in the root README.

| Stage | Time | Exit condition |
| --- | --- | --- |
| D1 Domain and storage | 1d | PostgreSQL adapter passes transaction, illegal-transition and sequence tests |
| D2 Queue and Worker | 1d | Competing workers cannot hold the same lease; expired work is reclaimable |
| D3 Agent and checkpoints | 1d | Deleting memory and replaying events rebuilds the same state hash |
| D4 Recovery and idempotency | 1d | Crash-after-tool and stale-worker tests reconcile every side effect |
| D5 MCP and Skills | 1d | Skills load progressively; unauthorized tools are invisible and uncallable |
| D6 Long-term memory | 1d | Correct same-user recall, zero cross-user recall and verified forgetting |
| D7 Security and audit | 1d | API/tool/memory/artifact negative authorization tests all pass |
| D8 Benchmark and observability | 1d | DeepSeek and Claude × H1/H2 rerun from one command with raw evidence |
| D9 Business workflow | 1d | Tool, memory, approval, recovery and artifact flow works end to end |
| D10 Long-running validation | 1d | A real 30min+ task and fresh-environment setup are documented |
| D11–D12 Buffer | 2d | Reliability, security and reproducibility defects only |

## Immediate next tasks

1. Implement SQLAlchemy models and the PostgreSQL `TaskRepository`/`EventStore` adapters.
2. Make task creation and cancellation transactional with event append and outbox write.
3. Add the `task_attempts` claim query using `FOR UPDATE SKIP LOCKED`.
4. Implement heartbeat, Reaper and fencing-token enforcement.
5. Add a deterministic reducer and replay tests before enabling real model calls.
