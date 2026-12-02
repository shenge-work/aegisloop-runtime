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

| Area | Available in this scaffold | Not implemented yet |
| --- | --- | --- |
| Task API | Create, idempotent retry, query, cancel and incremental event reads | PostgreSQL transactional adapter |
| Domain | Task state machine, Task/Event models, repository and event-store contracts | Attempt/Step reducers and full command processing |
| Recovery | Lease and fencing-token value object, Worker/Reaper entry points | Queue leasing, heartbeat, replay and checkpoints |
| Tools | Stable idempotency key and canonical request hash | MCP registry, remote invocation and reconciliation |
| Skills | Versioned manifest and progressive-disclosure summary | Retrieval, loading and runtime governance |
| Memory | Isolated MemoryRecord contract | pgvector storage, recall, conflict update and forgetting |
| Security | Server-mapped local identity, ownership checks and default-deny policy | OIDC/JWT, production RBAC/ABAC and RLS |
| Benchmark | Reproducible 96-run first-round plan | Braintrust execution adapter and real result ingestion |

## Architecture

```text
API / Web Console
  │ verified identity → policy and ownership checks
  ▼
Task Service ───────────── Control Plane
  ├─ Task state machine / budget / cancellation
  ├─ Event Store (source of truth)
  ├─ Queue + Lease + Fencing Token       [roadmap]
  └─ Outbox / Reaper                     [roadmap]
  ▼
Agent Worker ───────────── Data Plane    [roadmap]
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
```

The initial schema includes `tasks`, `task_events`, `task_attempts`, `tool_invocations`, `checkpoints` and `outbox`. Production adapters must make event append, state update and outbox write transactional; the in-memory adapter intentionally does not claim those guarantees.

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
