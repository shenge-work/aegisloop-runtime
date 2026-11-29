# ADR 0002: Evaluation platform

- Status: Accepted
- Date: 2026-11-29

## Context

The project needs controlled model × harness experiments without turning an observability service into the runtime itself. Evaluation evidence must remain reproducible if a vendor or model alias changes.

## Decision

Use Braintrust as the primary hosted experiment backend and OpenTelemetry as the trace protocol. Use Langfuse instead when self-hosting is mandatory. Keep the benchmark runner, deterministic scorers, raw JSON/events/traces and result storage independent.

Record requested and resolved model versions. Compare H1/H2 with the same model, tools, dataset snapshot and budgets. Use fake models for runtime correctness and reserve real-model matrices for quality evaluation.

## Consequences

The hosted option reduces evaluation infrastructure work. Raw evidence and platform-neutral contracts prevent lock-in. The team must still implement execution adapters and custom harness reports.
