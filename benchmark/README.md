# Benchmark

This directory contains versioned cases, reproducible execution plans, raw results and reports.

The default plan contains **8 cases × 2 models × 2 harnesses × 3 repetitions = 96 runs**.
It is a plan, not an execution result. No success rate, latency, cost or model ranking is
claimed before a real run completes.

```bash
PYTHONPATH=src:. python -m benchmark.runners.matrix
```

- `cases/`: controlled inputs, expected milestones and scorer references.
- `runners/`: model and harness matrix generation. Execution adapters land in D8.
- `results/`: generated raw JSON and traces. Ignored by Git except the reviewed plan.
- `reports/`: generated comparison reports. Never edit metrics by hand.

Recovery, authorization and duplicate-side-effect tests use `FakeModelProvider` and controlled
tool doubles under `tests/`; they are not multiplied by the real-model matrix.
