# AegisLoop Runtime

[![CI](https://github.com/shenge-work/aegisloop-runtime/actions/workflows/ci.yml/badge.svg)](https://github.com/shenge-work/aegisloop-runtime/actions/workflows/ci.yml)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

> Language: English · [中文版](README.md)

**A durable, auditable agent runtime for long-running, tool-using AI systems.**

AegisLoop Runtime is an independently designed implementation of an event-sourced Agent Runtime. It focuses on durable execution, explicit recovery semantics, governed tools and skills, long-term memory isolation, and reproducible model × harness benchmarks.

> **Project status: runnable implementation, calibration path verified.** D1–D10 cover event storage, leases and fencing, idempotent tools, MCP and skill governance, pgvector memory, JWT identity with approvals and audit, benchmark execution, a real-worker demo, a 30-minute soak, and a public-content scan, each with tests and evidence. **Real model quality, cost and latency have not been evaluated**: the repository ships no model credentials; the 96-case matrix now runs end-to-end on a deterministic FakeModel with per-cell aggregation, while real-model execution remains quota-limited.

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
| Task API | Create, idempotent retry, query, cancel, incremental event reads, SSE resume (`/stream` + `Last-Event-ID`); task and attempt enqueued in one transaction | Remote workers share the API database; SSE uses PostgreSQL `LISTEN/NOTIFY` with a 0.5s polling fallback when the trigger is absent, and the LISTEN connection does not auto-reconnect |
| Domain | Task state machine, reducer, checkpoint, replay consistency | Step-level state machines still expressed through the event sequence |
| Authorization | JWT scopes + ownership; RBAC-lite matrix of five roles × seven actions enforced on create/read/cancel, tools, approval decisions, artifacts and audit reads; `AUTHZ_DECISION` events, role inheritance, tenant grants, OIDC group mapping, per-call tool audit, role CRUD and persisted `authz_grants` | Policy expressions and multi-level approval chains; instances do not watch grant changes in the database |
| Recovery | Lease, heartbeat, fencing token, reaper, resume after a crash; resident worker pool and approval sweeper | Cross-region scheduling |
| Tools | Stable idempotency key, request hash, UNKNOWN reconciliation, at-least-once outbox; local and remote HTTP JSON-RPC MCP share one governed path with manifest checksum; typed file tools constrained by root, symlink and 1 MiB cap, writes approval-gated; workspace split into `uploads/deliver/tmp/repos` with writes limited to `deliver` and `tmp` | SSE/streamable MCP sessions, mTLS, retries and circuit breakers; no file locks or streaming reads; `repos/` has no git hooks |
| Delivery receipts | Every outbox attempt, failure and delivery writes `DELIVERY_ATTEMPTED`/`DELIVERY_FAILED` plus audit; one `message_delivery` row per outbound message; approval request/decision/escalation/expiry go through the outbox and an optional webhook sink, and an unconfigured sink leaves messages pending with a failed receipt | A webhook 2xx proves only that the endpoint returned, not third-party delivery; no IM sink, signing or dead-letter queue |
| Plan approval | `PlanProposal` object with propose, query, approve/reject and timeout sweep; approval dispatches a regular task and backfills the result | No multi-task DAG; no web approval card or dedicated completion event |
| Skills | BM25 shortlist (English terms + CJK bigrams, ties by id), `skill_selected` event, body injected through `SkillLoader` with checksum; three-state routing `#id` mention > `keyword` BM25 > `always_on` (400-token budget, estimated body cost in `context_tokens`), unknown mention fails closed; optional external reranker (flag, 3s timeout, fallback and cooldown) | Vector recall, CJK tokenizer, skill marketplace/hot reload; the four asset kinds are metadata only, slash-command execution and hooks are not implemented |
| Memory | pgvector pre-filtered recall (model + dimension isolation), per-step recall pinned in `MEMORY_RECALLED`, idempotent episodic write on success, forgetting tombstones, `GET/DELETE /v1/memories` | Default `hash-v1` is lexical, not semantic; the model has no write verb; no vector index or embedding cost accounting |
| Security | JWT (HS256), tenant mapping, four-eyes approval, append-only audit, artifact ownership; risk-graded policy bundle with approval suspend/resume; TTL-half escalation to a second approver selected from `authz_grants`; event payloads, audit reasons and OTel span attributes redacted (9 credential shapes) before storage/export, event payloads capped at 256 KiB | OIDC/RS256; metric attributes are not uniformly redacted |
| Scheduling | Attempt priority, `run_at` delays, tenant-fair claiming, cooperative cancellation; interval/once triggers advance by CAS and enqueue idempotently | Event triggers, misfire catch-up, distributed scheduling |
| Admission and backpressure | Global non-terminal task cap (PostgreSQL advisory lock), 429 `queue_saturated` + `Retry-After`, per-process model/tool semaphores, per-tenant/status queue-depth gauge | Cross-process global gate, fair admission per tenant, alerting rules |
| Kernel governance | Tenant registry and quota admission, in-transaction metering, usage ledger, audit hash chain and verify API; risk-graded policy bundle (K2-001) | Billing export and settlement; policy expressions, multi-level approval chains |
| Execution loop | Event-rebuilt context, `PROMPT_RENDERED` before every model call (hash/artifact), per-step memory recall pinned in `MEMORY_RECALLED`, JSON command parsing, identity-projected tools, gateway dispatch, observation feedback, step cap, high-risk approval suspend and resume | Parallel tools |
| Observability | Task/step/tool spans, event and token/latency metrics, `GET /v1/tasks/{id}/trace`, benchmark trace alignment | Log correlation, sampling and dashboards |
| Load tests | Two local worker processes × 2 concurrency against real PostgreSQL, 40-task report with throughput, queue latency, claim distribution and attempt counts, asserted in the script | Two hosts, network partitions, fault injection, sustained load |
| Benchmark | 96 deterministic runs aggregated by `case × model × harness` cell (n / mean / P50 / P95 / tokens / cost / failure kinds), scorer, provenance report; the report also carries cache_hit_rate, context_occupancy and a first-run probe, with null for missing data; every plan/result carries a `harness_digest` (source-tree hash plus capability declaration); optional DeepEval semantic grader (20-case fixture, dataset checksum, `SCORED`/`JUDGE_UNSTABLE`/`GRADER_ERROR`); `GET /v1/benchmark-runs` lists real reports under `benchmark/reports` and the console renders report `cells` | Real-model execution and a real judge, Braintrust sync; `POST /v1/benchmark-runs` still returns 501, the async matrix job is not wired into the runtime |
| Demo and soak | Five reproducible shots, external SIGKILL recovery, 30-minute soak (3050 tasks, 0 failures), single 31-minute task evidence | No cross-region or real-model load |

## Architecture

```text
API / Web Console
  │ verified identity → policy and ownership checks
  ▼
Task Service ───────────── Control Plane
  ├─ Task state machine / budget / cancellation / plan approval
  ├─ Event Store (source of truth, redacted and capped on write)
  ├─ Queue + Lease + Fencing Token
  └─ Outbox / delivery receipts / Reaper
  ▼
Agent Worker ───────────── Data Plane
  ├─ Planner / Model Provider / Context Builder
  ├─ Tool Gateway → MCP Registry
  ├─ File tools (uploads / deliver / tmp / repos zones)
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
- **H2:** the benchmark runner now drives real `ContextBuilder`, memory recall, skill selection, artifact offload and approval suspend/resume from `features`; H1 keeps memory/skills/offload/approval off. The two tiers now differ by events and tool sets, not prompt text. The benchmark now reuses the production `TaskRunner` through injected in-memory event/attempt ports instead of maintaining a parallel loop; `execute.py` is a FakeModel calibration path, not runtime evidence. Real-model runs are still pending.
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
| GET | `/v1/tasks/{id}/stream` | SSE stream with `after` and `Last-Event-ID` resume |
| GET | `/v1/tasks/{id}/trace` | Span causal chain for one task |
| GET | `/v1/memories?limit=n` | Read the caller's memories (`tasks:read`) |
| DELETE | `/v1/memories/{id}` | Forget one of the caller's memories, keeping a text-free tombstone (`tasks:write`) |
| POST | `/v1/tasks/{id}/cancel` | Cancel or request cancellation |
| POST | `/v1/tasks/{id}/approvals` | Open an approval for a suspended task |
| POST | `/v1/approvals/{id}/decision` | Approve or reject; the creator cannot self-approve |
| POST | `/v1/approvals/{id}/consume` | Consume an approval and resume the approved action |
| POST | `/v1/plans` | Propose a plan-level approval object |
| GET | `/v1/plans?limit=n` | List plans by tenant; approvers see the whole tenant, other roles only their own |
| GET | `/v1/plans/{id}` | Read plan status and backfilled result |
| POST | `/v1/plans/{id}/decision` | Approve or reject a plan |
| POST/GET/DELETE | `/v1/triggers` | Create, list and delete interval/once triggers |
| GET | `/v1/authz/me` | Effective roles and actions for the caller |
| GET | `/v1/authz/roles` | Role catalogue (owner/auditor with `audit:read`) |
| GET/POST/DELETE | `/v1/authz/grants` | Read, write and revoke tenant role grants |
| GET | `/v1/usage` | Token, tool-call and cost usage by tenant and period |
| GET/POST/PUT | `/v1/tenants`, `/v1/tenants/{id}`, `/v1/tenants/{id}/quota` | Tenant config, creation and quota updates |
| GET | `/v1/audit`, `/v1/audit/verify` | Read the audit chain and verify its integrity |
| GET | `/v1/benchmark-runs` | List summaries from `benchmark/reports/*.json`, newest `generated_at` first |
| GET | `/v1/benchmark-runs/{run_id}` | Read the full report; unlisted ids return 404 |
| POST | `/v1/benchmark-runs` | Returns 501 until the execution adapter is implemented |

## Development

```bash
make test          # pytest
make lint          # Ruff lint and format checks
make matrix        # Generate a deterministic benchmark plan
make benchmark     # Deterministic calibration: 96 runs (3 repeats) with provenance and per-cell aggregation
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

The schema includes `tasks`, `task_events`, `task_attempts`, `tool_invocations`, `checkpoints`, `outbox`, `memories`, `approvals`, `audit_log`, tenant/quota/metering tables, `message_delivery`, `plan_requests` and `authz_grants` (migrations `0001`–`0018`). Production adapters must make event append, state update and outbox write transactional; the in-memory adapter intentionally does not claim those guarantees.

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
- [ADR 0003: Ecosystem adoption boundary](docs/adr/0003-ecosystem-adoption.md)
- [ADR 0004: RBAC-lite and authorization decisions](docs/adr/0004-rbac-lite.md)
- [ADR 0005: DeepEval as a metric library only](docs/adr/0005-deepeval-grader.md)
- [Third-party reference and absorption list (open-go-work)](docs/reference-open-go-work.md)
- [Scale-up assessment and deferred items](docs/evidence/scale-up-assessment.md)

## Contributing and security

See [CONTRIBUTING.md](CONTRIBUTING.md). Do not open public issues containing secrets, private datasets or sensitive traces; use the process in [SECURITY.md](SECURITY.md).

## License

[MIT](LICENSE) © 2026 AegisLoop Runtime contributors
