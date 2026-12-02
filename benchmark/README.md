# Benchmark

This directory contains versioned cases, reproducible execution plans, raw results and reports.

The default plan contains **8 cases × 2 models × 2 harnesses × 3 repetitions = 96 runs**.
It is a plan, not an execution result. No success rate, latency, cost or model ranking is
claimed before a real run completes.

```bash
PYTHONPATH=src:. python -m benchmark.runners.matrix
```

- `cases/`: controlled inputs, expected milestones and scorer references.
- `runners/`: matrix generation plus the deterministic execution adapter (`runners/execute.py`).
- `results/`: generated raw JSON and traces. Ignored by Git except the reviewed plan.
- `reports/`: generated comparison reports. Never edit metrics by hand.

Recovery, authorization and duplicate-side-effect tests use `FakeModelProvider` and controlled
tool doubles under `tests/`; they are not multiplied by the real-model matrix.

## Calibration run

```bash
make benchmark   # 32 runs: 8 cases × 2 models × 2 harnesses, one repetition each
```

`runners/execute.py` drives the real `AgentLoop` with `FakeModelProvider`, then scores the
committed payloads and writes `results/dev-run.json` plus `reports/dev-run.json`. Under the
default `.gitignore` these files stay local; the plan stays versioned.

The run records `run_id`, code commit, resolved model version, harness version, raw responses,
committed payloads, `state_hash` and a written score reason for every run. A `PLANNED` entry is
never counted as a success, and `planned_unexecuted` stays visible in the report. The platform
upload is optional: if it fails, the raw result on disk is untouched.
