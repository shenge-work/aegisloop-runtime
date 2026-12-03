# AegisLoop Runtime

[![CI](https://github.com/shenge-work/aegisloop-runtime/actions/workflows/ci.yml/badge.svg)](https://github.com/shenge-work/aegisloop-runtime/actions/workflows/ci.yml)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

> Language: English · [中文版](README.md)

**A durable, auditable agent runtime for long-running, tool-using AI systems.**

AegisLoop Runtime is an independently designed implementation of an event-sourced Agent Runtime. It focuses on durable execution, explicit recovery semantics, governed tools and skills, long-term memory isolation, and reproducible model × harness benchmarks.

> **Project status: runnable implementation, calibration path verified.** D1–D10 cover event storage, leases and fencing, idempotent tools, MCP and skill governance, pgvector memory, JWT identity with approvals and audit, benchmark execution, a real-worker demo, a 30-minute soak, and a public-content scan, each with tests and evidence. **Real model quality, cost and latency have not been evaluated**: the repository ships no model credentials and the 96-case matrix is still a plan.

## Why AegisLoop?

Long-running agents need more than a prompt loop. A worker can crash after a tool succeeds, an expired worker can try to commit stale output, and a model can attempt to access another user's memory. AegisLoop puts those concerns in the control plane instead of trusting the model to handle them.

- **Events are the source of truth.** Checkpoints only accelerate recovery.
- **At-least-once execution is stated honestly.** Stable idempotency keys, request hashes and reconciliation protect side effects; exactly-once is not assumed.
- **Task, Attempt and Step are separate.** Retries do not erase user-visible history.
- **The model does not control authorization.** Identity, scope, ownership, budgets and commits stay deterministic.
- **Benchmarks separate model quality from runtime correctness.** Real models test task quality; fake models test recovery and security.

## Current capabilities

| Area | Implemented (tests and evidence) | Not implemented yet / known limits |
| --- | --- | --- |
| Task API | Create, idempotent retry, query, cancel, incremental event reads; PostgreSQL transactional adapter | None |
| Domain | Task state machine, reducer, checkpoint, replay consistency | Step-level state machines still expressed through the event sequence |
| Recovery | Lease, heartbeat, fencing token, reaper, resume after a crash | Cross-region scheduling and priority queues |
| Tools | Stable idempotency key, request hash, UNKNOWN reconciliation, at-least-once outbox | Remote MCP transport (currently in-process MCP semantics) |
| Skills | Versioned manifest, checksum validation, on-demand loading | None |
| Memory | pgvector pre-filtered recall, conflict update, forgetting tombstones | None |
| Security | JWT (HS256), tenant mapping, four-eyes approval, append-only audit, artifact ownership | OIDC/RS256 and a production RBAC policy engine |
| Benchmark | 96-case plan, deterministic runner, scorer, provenance report | Real-model execution, Braintrust sync |
| Demo and soak | Five reproducible shots, external SIGKILL recovery, 30-minute soak (3050 tasks, 0 failures) | No multi-host, cross-region or real-model load |

## Architecture

```text
API / Web Console
  │ verified identity → policy and ownership checks
  ▼
Task Service ───────────── Control Plane
  ├─ Task state machine / budget / cancellation
  ├─ Event Store (source of truth)
  ├─ Queue + Lease + Fencing Token
  └─ Outbox / Reaper
  ▼
Agent Worker ───────────── Data Plane
  ├─ Planner / Model Provider / Context Builder
  ├─ Tool Gateway → MCP Registry
  ├─ Skill Registry / Loader
  ├─ Memory Service → PostgreSQL + pgvector
  └─ Artifact Store → S3 / MinIO
  ▼
OpenTelemetry + Benchmark Runner + Raw Result Store
```

The model may propose a command, but only the control plane can validate and commit it. Completed model output, tool results and approval decisions must be recorded before recovery can reuse them.

## Quickstart

### Requirements

- Python 3.12–3.14
- PostgreSQL 16 + pgvector when you need durable execution
- Docker with Compose, or the embedded PostgreSQL fallback below if you have neither Docker nor Homebrew

### Run locally without Docker

```bash
git clone https://github.com/shenge-work/aegisloop-runtime.git
cd aegisloop-runtime
cp .env.example .env
make setup
make test
make run
```

The API listens on `http://localhost:8000`. Interactive OpenAPI documentation is at `/docs`.

**Durable backend without Docker or Homebrew.** `pgserver` ships a real PostgreSQL 16 binary plus pgvector, so migrations and transactions behave the same as production:

```bash
make db-up        # starts PostgreSQL, keeps it running, prints the URL
make migrate      # applies the initial event-sourced schema
make db-url       # print DATABASE_URL only, for scripts and CI
```

The embedded server is a local development convenience, not a production deployment. If you already run PostgreSQL or Docker Compose, set `DATABASE_URL` yourself and skip `make db-up`.

**Switch persistence to PostgreSQL.** Default is `PERSISTENCE_BACKEND=memory`, which loses tasks on restart. With the database running:

```bash
export PERSISTENCE_BACKEND=postgres
export DATABASE_URL="$(make db-url)"
make run          # /health/ready now reports "persistence": "postgres"
```

Tests run the same persistence contract against both backends. The PostgreSQL arm is skipped unless you point it at a database:

```bash
AEGISLOOP_TEST_DATABASE_URL="$(make db-url)" make test
```

```bash
# Health
curl http://localhost:8000/health/ready

# Create a task. tenant_id and user_id come from server-side local identity configuration.
curl -X POST http://localhost:8000/v1/tasks \
  -H 'Authorization: Bearer local-dev-token' \
  -H 'Content-Type: application/json' \
  -d '{
    "goal": "Create a cited research report",
    "client_request_id": "demo-request-001",
    "harness_version": "h1-basic-v1",
    "model_config": {"provider": "deepseek", "model": "deepseek-flash"},
    "budget": {"max_tokens": 60000, "max_tool_calls": 20}
  }'

# Query task and events using the returned task id
curl http://localhost:8000/v1/tasks/TASK_ID \
  -H 'Authorization: Bearer local-dev-token'
curl 'http://localhost:8000/v1/tasks/TASK_ID/events?after=0' \
  -H 'Authorization: Bearer local-dev-token'
```

> The fixed local token is a development adapter only. Do not deploy `APP_ENV=local` or the example token to a public environment.

### Start infrastructure with Docker

```bash
cp .env.example .env
docker compose up --build
# In another shell, after installing the development environment:
.venv/bin/alembic upgrade head
```

The default API still uses the in-memory adapter for scaffold development. Selecting the PostgreSQL repository is a D1 integration task; running Docker does not silently enable durable execution.

## Benchmark plan

Generate the first-round model × harness matrix:

```bash
make matrix
# 8 cases × 2 models × 2 harnesses × 3 repetitions = 96 planned runs
```

| Model role | Requested model | Recorded version |
| --- | --- | --- |
| Cost-sensitive baseline | `deepseek-flash` | `DeepSeek-V4.1-Flash-1017` in the initial plan; refresh before execution |
| Strong-capability baseline | `claude-sonnet-5` | `claude-sonnet-5` |

The generator writes `benchmark/results/matrix-plan.json` with deterministic run IDs and a plan digest. `PLANNED` is the only initial status. No success rate, latency, cost or ranking is fabricated.

- **H1:** basic agent loop, fixed tools, no long-term memory, no skill disclosure or artifact offload.
- **H2:** same tools plus memory, skill retrieval, artifact offload, context compression, budgets and approvals.
- Provider-hosted web search and code execution are disabled in comparisons; external actions use the same Tool Gateway.
- Recovery, security and duplicate-side-effect tests use `FakeModelProvider` and controlled tool doubles, not the real-model matrix.
- Braintrust is the primary experiment backend; Langfuse is the self-hosted alternative. Raw JSON, events and traces remain the evidence source.

### Real models through an OpenAI-compatible relay

`benchmark/runners/execute.py` runs the deterministic model only; it proves the pipeline. Real models enter the same event-sourced runtime through the OpenAI-compatible adapter.

```bash
export LLM_API_KEY=sk-...                      # environment or .env only
export LLM_BASE_URL=https://aihubmix.com/v1    # AiHubMix default endpoint
export LLM_MODEL=deepseek-v4.1-flash-1017
export LLM_PROXY=http://127.0.0.1:7897         # optional; AiHubMix needs one from some networks

make check-provider    # list models + one chat smoke test
make benchmark-live    # single-turn control: goal only, no tools, writes live-<model>.json
make benchmark-agent   # real loop: model -> Tool Gateway -> events -> score, agent-<model>.json
```

The two paths differ in what they can prove:

- `live` is a single-turn control. It sends the goal without the Tool Gateway, so it only shows connectivity, latency, tokens and format, and 6 of 8 cases stay unscored.
- `agent` is the real loop. Each case exposes only the tools it declares; calls go through the `McpGateway` registry, access controller and idempotent executor; every model result and tool result is committed as an event and sealed with a `state_hash`. Scoring reads committed events, so all 8 cases carry observable signals.

Scores are a ratio over observable steps, not a quality judgement: each case lists checks (was a given tool called, did it produce an artifact, does the answer cite it, was approval requested before the sensitive write) and scores the fraction that passed. `h1` accepts a plain-text answer; `h2` requires the strict JSON tool protocol plus done criteria and a budget, so the gap between them is the harness contribution.

One measured run (`flint-v1.1-free` / `h1-basic-v1`, 8 cases): all 8 scored, `completed=5 / incomplete=1 / failed=2`, mean 0.5417, 3.1 steps and 7.1 events on average. The two failures are empty model messages; one case finished the tool chain but never wrote a wrap-up answer. Details live in `benchmark/results/agent-*.json` and `benchmark/reports/agent-*.json` (local, gitignored).

Limits, stated plainly: the default budget is 5 tool calls plus one wrap-up turn, the model must keep the JSON protocol (`h1` relaxes this to plain text), and weak models can still return empty messages or repeat the same tool. A relay can also answer HTTP 200 with a "free quota exhausted" notice, recorded as `QUOTA_EXHAUSTED`; a 429 that means the daily allowance is gone fails fast instead of retrying inside the minute window.

See [`benchmark/README.md`](benchmark/README.md).

## Project layout

```text
aegisloop-runtime/
├── src/aegisloop/
│   ├── api/                 # FastAPI composition, identity dependency and routes
│   ├── application/         # Task service and infrastructure-neutral ports
│   ├── core/                # Settings and shared configuration
│   ├── domain/              # Task/Event models, enums, errors and state machine
│   ├── execution/           # Lease, Worker and Reaper entry points
│   ├── infrastructure/      # In-memory repository/event store and FakeModel
│   ├── memory/              # Long-term memory contracts
│   ├── observability/       # OpenTelemetry setup
│   ├── security/            # Identity and default-deny policy
│   ├── skills/              # Skill manifest and progressive disclosure
│   └── tools/               # Idempotency and request hashing
├── benchmark/
│   ├── cases/               # Controlled task definitions and scorer references
│   ├── runners/             # Reproducible model × harness matrix
│   ├── results/             # Generated raw evidence
│   └── reports/             # Generated comparisons
├── migrations/              # Initial PostgreSQL event/lease/idempotency schema
├── tests/
│   ├── unit/                # Domain and application behavior
│   ├── contract/            # Event-store semantics
│   ├── recovery/            # Lease and fencing-token behavior
│   ├── security/            # Scope and ownership checks
│   └── integration/         # HTTP API smoke tests
├── docs/                    # Architecture, ADRs and implementation roadmap
└── .github/workflows/       # Reproducible CI
```

## API surface

| Method | Path | Current behavior |
| --- | --- | --- |
| GET | `/health/live` | Liveness probe |
| GET | `/health/ready` | Readiness and active persistence adapter |
| GET | `/v1/info` | Project and scaffold version |
| POST | `/v1/tasks` | Create or idempotently return a task |
| GET | `/v1/tasks/{id}` | Query an owned task |
| GET | `/v1/tasks/{id}/events?after=seq` | Incrementally read events |
| POST | `/v1/tasks/{id}/cancel` | Cancel or request cancellation |
| POST | `/v1/benchmark-runs` | Returns 501 until the execution adapter is implemented |

## Development

```bash
make test          # pytest
make lint          # Ruff lint and format checks
make matrix        # Generate a deterministic benchmark plan
make benchmark     # Deterministic calibration: 32 runs with provenance
make demo          # Five real-worker shots: normal, recovery, cross-tenant, duplicate, approval
make kill-demo     # SIGKILL a worker from outside, then reap and resume it
make soak          # 30 minutes with periodic crashes, races and duplicate deliveries
make scan          # Credentials, local paths and private identifiers (tree + history)
```

Demos need a migrated PostgreSQL:

```bash
make db-up         # terminal 1, keep it running
make migrate       # terminal 2
make demo
```

The schema includes `tasks`, `task_events`, `task_attempts`, `tool_invocations`, `checkpoints`, `outbox`, `memories`, `approvals`, `audit_log`. Production adapters must make event append, state update and outbox write transactional; the in-memory adapter intentionally does not claim those guarantees.

## Design documents

- [Documentation index and reading order](docs/README.md)
- [Authoritative technical plan](docs/technical-plan.md)
- [Execution and verification playbook](docs/execution-playbook.md)
- [Environment baseline and startup](docs/environment.md)
- [Roadmap and stage status](docs/roadmap.md)
- [Actual verification results](docs/verification-log.md)
- [Architecture and execution semantics](docs/architecture.md)
- [ADR 0001: Event-sourced runtime](docs/adr/0001-event-sourced-runtime.md)
- [ADR 0002: Evaluation platform](docs/adr/0002-evaluation-platform.md)
- [Implementation roadmap](docs/roadmap.md)

## Contributing and security

See [CONTRIBUTING.md](CONTRIBUTING.md). Do not open public issues containing secrets, private datasets or sensitive traces; use the process in [SECURITY.md](SECURITY.md).

## License

[MIT](LICENSE) © 2026 AegisLoop Runtime contributors
