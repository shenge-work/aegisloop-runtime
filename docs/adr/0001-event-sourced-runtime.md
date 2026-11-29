# ADR 0001: Event-sourced runtime

- Status: Accepted
- Date: 2026-11-29

## Context

Long-running agent tasks can outlive a worker process and include model calls, tools and approvals. In-memory graph state cannot provide a complete recovery or audit record.

## Decision

Use an append-only event log as the source of truth. Checkpoints are disposable acceleration snapshots. Separate Task, Attempt and Step state, and reject stale worker commits with fencing tokens.

Use at-least-once execution with stable idempotency keys, request hashes and reconciliation. Do not describe persistence as exactly-once execution.

## Consequences

Recovery and audit become explicit and testable. The cost is a reducer, versioned event schemas and more careful transaction boundaries. Arbitrary code DAG replay is deferred until the small command set is stable.
