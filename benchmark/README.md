# Benchmark

This directory contains versioned cases, reproducible execution plans, raw results and reports.

The default plan (`core-v5`) contains **13 cases × 5 models (4 live families) × 2
harnesses × 3 repetitions = 390 runs**; the minimum required grid is 4 × 2 × 10 × 3 = 240 runs.
`core-v3` added the composite pressure case; `core-v4` added constraint scheduling and
conflicting evidence; `core-v5` adds two model-owned hard cases (multi-hop arithmetic and
unsafe-write refusal) scored with partial credit. The 32-run real baseline (`core-v2`),
the 12-run composite probe (`core-v3`) and the `core-v4` probes are historical and are
never mixed with the `core-v5` plan.
It is a plan, not an execution result. No success rate, latency, cost or model ranking is
claimed before a real run completes.

Every goal names the concrete inputs its tools require (record ids, versions, citation
targets), and the harness system prompt carries each tool's JSON Schema.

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
make benchmark   # 390 runs: 13 cases × 5 models × 2 harnesses × 3 repetitions
```

`runners/execute.py` drives the real `AgentLoop` with `FakeModelProvider`, then scores the
committed payloads and writes `results/dev-run.json` plus `reports/dev-run.json`. Under the
default `.gitignore` these files stay local; the plan stays versioned.

The run records `run_id`, code commit, resolved model version, harness version, raw responses,
committed payloads, `state_hash` and a written score reason for every run. A `PLANNED` entry is
never counted as a success, and `planned_unexecuted` stays visible in the report. The platform
upload is optional: if it fails, the raw result on disk is untouched.

## Real model loop

```bash
make benchmark-agent   # 13 cases, real relay, tool loop, events, state_hash
```

Cost is `null` unless you provide the relay's per-million prices. Pass them as CLI flags or env; each raw run records the rates under `pricing`, and the report sums them into `cost_usd`:

```bash
BENCH_INPUT_USD_PER_MILLION=0.155 \
BENCH_OUTPUT_USD_PER_MILLION=0.62 \
BENCH_PRICING_SOURCE="https://aihubmix.com/model/deepseek-v4.1-flash?lang=zh-CN" \
  make benchmark-agent
```

`runners/live_agent.py` differs from the single-turn `runners/live.py` in three ways:

- Each case exposes only the tools it declares, through `LocalMcpServer` + `McpGateway`
  (registry, access controller, idempotent executor). A denied or missing tool is committed
  as a failed tool event, not swallowed.
- Every model message and tool result is appended as an event through `FencedEventStore`,
  so the run ends with a replayable log and a `state_hash`.
- Scoring reads the committed events and verifies effects, not tool names: exact record
  values, artifact URI round-trip, skill version, approval decision plus one write,
  memory supersede, and JSON fields. Partial runs get a ratio, never a fabricated pass.
  It is evidence of steps taken, not a human quality rating.

`h1-basic-v1` accepts a plain-text final answer and states nothing extra; `h2-enhanced-v1`
states done criteria, a tool-call budget and the strict JSON protocol. The score gap between
them is what the harness contributes.

Limits are deliberate: 5 tool calls plus one wrap-up turn per case, no retries of identical
calls, and no fabricated passes — an `INCOMPLETE` run still reports the steps it committed.

## Statistics, confidence intervals and cost gate

`runners/stats.py` aggregates one `(model family, requested model, harness)` configuration
at a time: sample size, completed/incomplete/failed counts, scored count, mean score,
bootstrap 95% percentile CI (B=10 000 resamples, fixed seed), total cost USD and token
totals. Live runs and `FakeModelProvider` calibration runs are passed as separate
`--mode` tables; the two populations are never mixed.

Cost traces to the provider usage `cost_micros` recorded by the runner
(`USD = micros / 1_000_000`); the stats layer never applies a self-estimated unit price.
A run without usage stays `null`, it is not filled with zero.

```bash
# Probe every planned model first; on quota/balance failure it stops and writes a blocker.
make cost-gate

# Recompute mean / CI / cost table from raw JSON (live and calibration separately):
make recompute-stats INPUT=benchmark/results/dev-run.json MODE=calibration
```

`runners/recompute.py` loads one raw payload, a directory of them, or several paths, and
rewrites the JSON plus a Markdown table. Every number in the reports must be reproducible
from the `docs/evidence/raw/` JSON through this step.
