# Benchmark

This directory contains versioned cases, reproducible execution plans, raw results and reports.

The default plan contains **11 cases × 2 models × 2 harnesses × 3 repetitions = 132 runs**. `core-v3` added the composite pressure case; `core-v4` added two model-owned cases (constraint scheduling and conflicting evidence). The 32-run real baseline was measured on the earlier 8-case `core-v2` dataset; the 12-run composite probe is `core-v3`; neither is silently mixed with the new `core-v4` plan.
It is a plan, not an execution result. No success rate, latency, cost or model ranking is
claimed before a real run completes.

Cases are `core-v2`: every goal names the concrete inputs its tools require (record ids,
versions, citation targets), and the harness system prompt carries each tool's JSON Schema.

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

## Real model loop

```bash
make benchmark-agent   # 11 cases, real relay, tool loop, events, state_hash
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
