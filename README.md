# AegisLoop Runtime

[![CI](https://github.com/shenge-work/aegisloop-runtime/actions/workflows/ci.yml/badge.svg)](https://github.com/shenge-work/aegisloop-runtime/actions/workflows/ci.yml)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

> 当前语言：中文 · [切换到英文版](README.en.md)

**面向长时间运行、需要调用工具的 AI 系统的持久化、可审计 Agent 运行时。**

AegisLoop Runtime 是一个独立设计的事件溯源 Agent Runtime 实现，专注于持久化执行、明确的恢复语义、受治理的工具与技能、长期记忆隔离，以及可复现的「模型 × 脚手架」基准测试。

> **项目状态：可运行实现，校准路径已验证。** D1–D12 的事件存储、租约与 fencing、幂等工具、MCP 与 Skill 治理、pgvector 记忆、JWT 身份与审批审计、基准执行器、真实 Worker 演示、30 分钟长稳、任务终态、预算拦截与常驻 worker 均有测试与证据。真实模型完成 32 组 `core-v2` 首轮（2 模型 × 2 Harness × 8 case × 1 次，H2 两模型均 1.0，H1 为 0.4479 / 0.4062，成本 `$0.165`）和一个 `core-v3` 复合压力 case（2 模型 × 2 Harness × 3 次：H2 均 1.0，H1 均 0.1667，成本 `$0.185`）。`core-v4` 又加了两个“Harness 无法代劳”的模型能力 case（约束调度、冲突证据），runner 与评分已接、脚本化验证通过；AiHubMix 账户余额耗尽，真实首轮未跑。H2 仍触顶，模型排名不成立；完整 132 组暂不补。仓库不含模型凭据，确定性 FakeModel 的 132 组仍只作校准。

## 为什么选择 AegisLoop？

长时间运行的 Agent 需要的远不止一个提示词循环。Worker 可能在工具执行成功后崩溃，过期 Worker 可能尝试提交陈旧结果，模型也可能试图访问其他用户的记忆。AegisLoop 把这些关切放进控制平面，而不是依赖模型自行处理。

- **事件是唯一事实来源。** Checkpoint 只用于加速恢复。
- **如实声明 at-least-once 执行。** 稳定幂等键、请求哈希与对账机制保护副作用；不假设 exactly-once。
- **Task、Attempt 与 Step 相互分离。** 重试不会抹掉用户可见的历史。
- **模型不掌控授权。** 身份、scope、所有权、预算与提交均保持确定性。
- **基准测试区分模型质量与运行时正确性。** 真实模型测任务质量，假模型测恢复与安全。

## 当前能力

| 领域 | 已实现（有测试与证据） | 尚未实现 / 已知限制 |
| --- | --- | --- |
| Task API | 创建、幂等重试、查询、取消、增量事件读取、SSE 断点续传（`/stream` + `Last-Event-ID`）；创建即在同一事务内入队；PostgreSQL 事务适配器 | 远程 worker 与 API 仍共用数据库，无跨区域调度；SSE 走 PostgreSQL `LISTEN/NOTIFY`，无触发器时回退 0.5 秒轮询，LISTEN 断线不自动重建 |
| 领域模型 | 任务状态机、Reducer、Checkpoint、重放一致性 | Step 级独立状态机仍由事件序列表达 |
| 授权 | JWT scopes + 所有权；RBAC-lite 五角色 × 七动作，任务创建/读取/取消、工具、审批决定、Artifact、审计查询已强制；`AUTHZ_DECISION` 任务事件、角色继承、租户级授权、OIDC group 映射、工具逐调用审计、角色 CRUD 与 `authz_grants` 持久化授权已接 | 策略表达式与多级审批链未做；多实例不自动感知 DB 授权变更 |
| 恢复 | 租约、心跳、fencing token、reaper、崩溃后续跑；常驻 WorkerPool 与审批过期扫描 | 跨区域调度 |
| 工具 | 稳定幂等键、请求哈希、UNKNOWN 对账、Outbox at-least-once；本地工具与远端 HTTP JSON-RPC MCP 共用同一治理路径，调用前校验清单 checksum；类型化文件工具（read/write/patch/search）受根目录、symlink 与 1 MiB 上限约束，写操作走审批；工作区默认分 `uploads/deliver/tmp/repos` 四区，写只允许落在 `deliver` 与 `tmp` | SSE/streamable MCP 会话、mTLS、重试与熔断；无文件锁与流式读；`repos/` 未接 git hooks |
| 投递回执 | outbox 每次投递尝试、失败与送达都落 `DELIVERY_ATTEMPTED`/`DELIVERY_FAILED` 事件并写审计，`message_delivery` 一消息一行可追责；审批请求/决定/升级/过期走 outbox，可配 webhook sink，未配置时消息保持 pending 并记失败 | webhook 只验证 2xx，不代表第三方已读；无 IM sink、签名与死信 |
| 计划审批 | `PlanProposal` 计划级对象：提出、查询、批准/拒绝、超时 sweep；批准后派发普通 Task 并回填结果 | 不拆多任务 DAG；无 Web 审批卡与独立“计划完成”事件 |
| 技能 | BM25 短名单（英文词 + 中文二元组、同分按 id）、`skill_selected` 事件、正文经 `SkillLoader` 按 checksum 注入；三态路由 `#包名` 点名必选 > `keyword` BM25 > `always_on` 常驻（token 预算 400，按正文估算计入 `context_tokens`），点名不存在明确失败；可选外部 reranker（flag、3 秒超时、失败回退与冷却） | 向量召回、中文分词器、技能市场/热更新；四类资产只落了 `kind` 元数据，斜杠命令执行与 hooks 未做 |
| 记忆 | pgvector 预过滤召回（模型名 + 维度隔离）、每步召回并落 `MEMORY_RECALLED` 钉版、任务终态情节记忆幂等写入、遗忘墓碑、`GET/DELETE /v1/memories` | 默认 `hash-v1` 词法嵌入，非语义；模型不主动写记忆；无向量索引与嵌入成本核算 |
| 安全 | JWT（HS256）、tenant 映射、四眼审批、只追加审计、Artifact 归属；策略包风险分级与审批挂起/唤醒；TTL 过半从 `authz_grants` 升级第二审批人；事件 payload、审计 reason 与 OTel span 属性落账/导出前脱敏（9 类凭据），事件 payload 另有 256 KiB 截断，上限可配 | OIDC/RS256；metrics 属性未统一脱敏 |
| 调度 | attempt 优先级、`run_at` 延迟执行、租户公平认领、协作式取消；interval/once 触发器按 CAS 推进且幂等建任务 | 事件触发器、misfire 补跑、分布式调度 |
| 准入与背压 | 全局非终态任务上限（PostgreSQL advisory lock 串行化）、超限 429 `queue_saturated` + `Retry-After`、进程内模型/工具独立并发闸、按租户/状态队列深度 gauge | 跨进程全局闸、按租户公平准入与告警规则 |
| 内核治理 | 租户注册与配额准入、同事务计量、usage ledger、审计哈希链与 verify API；策略包与风险分级（K2-001）已接 | 账单导出与结算；策略表达式、多级审批链 |
| 执行闭环 | 事件重建上下文、每次模型调用前记录 `PROMPT_RENDERED`（hash/artifact）、每步记忆召回与 `MEMORY_RECALLED` 钉版、JSON 命令解析、按准入身份投影工具、网关派发、观察回灌、步数上限、高风险挂起审批并按批准动作续跑 | 并行工具 |
| 观测 | 任务/步骤/工具三层 span、事件与 token/延迟指标、`GET /v1/tasks/{id}/trace` 单 id 还原因果链、benchmark trace 对齐 | 日志关联、采样与看板 |
| 压测 | 本地两 worker 进程 × 2 并发 + 真实 PostgreSQL 的 40 任务压测；报告含吞吐、排队延迟、认领分布、工具调用次数与 attempt_count，脚本内置断言 | 真两机、网络分区、故障注入与持续压测 |
| 基准测试 | 132 组确定性校准 + 32 组 `core-v2` 真实首轮 + 12 组 `core-v3` 复合压力 + 2 个 `core-v4` 模型能力 case（真实首轮待充值），`case × model × harness` cell 聚合（n/均分/P50/P95/tokens/cost/失败分类）、逐效果评分器、溯源报告；报告含 cache_hit_rate、context_occupancy 与首条 probe，缺数据为 null；每条计划/结果带 `harness_digest`；可选 DeepEval 语义评分器（20 case fixture、dataset checksum、`SCORED`/`JUDGE_UNSTABLE`/`GRADER_ERROR` 三态）；`GET /v1/benchmark-runs` 读取 `benchmark/reports` 真实报告 | H2 触顶，完整 132 组未执行；`core-v4` 真实首轮待充值；真实 judge 与 Braintrust 同步；`POST /v1/benchmark-runs` 仍返回 501 |
| 演示与长稳 | 五个可复跑镜头、外部 SIGKILL 恢复（含 25 步长任务中点 kill）、单步模型/工具超时、30 分钟长稳（3050 任务 0 失败）、单任务 31 分钟（1880.9s、28 事件无缺口） | 未覆盖跨区域与真实模型负载 |

## 架构

```text
API / Web 控制台
  │ 已验证身份 → 策略与所有权检查
  ▼
Task Service ───────────── 控制面
  ├─ 任务状态机 / 预算 / 取消 / 计划级审批
  ├─ Event Store（唯一事实来源，写入前脱敏与截断）
  ├─ 队列 + 租约 + Fencing Token
  └─ Outbox / 投递回执 / Reaper
  ▼
Agent Worker ───────────── 数据面
  ├─ Planner / Model Provider / Context Builder
  ├─ Tool Gateway → MCP Registry
  ├─ 文件工具（uploads / deliver / tmp / repos 四区）
  ├─ Skill Registry / Loader
  ├─ Memory Service → PostgreSQL + pgvector
  └─ Artifact Store → S3 / MinIO
  ▼
OpenTelemetry + Benchmark Runner + 原始结果存储
```

模型可以提出命令，但只有控制平面能验证并提交命令。完成的模型输出、工具结果与审批决定必须先被记录，恢复时才能复用。

## 快速开始

### 环境要求

- Python 3.12–3.14
- 需要持久化执行时，使用 PostgreSQL 16 + pgvector
- Docker + Compose；如果既没有 Docker 也没有 Homebrew，可使用下面的嵌入式 PostgreSQL 方案

### 不使用 Docker 在本地运行

```bash
git clone https://github.com/shenge-work/aegisloop-runtime.git
cd aegisloop-runtime
cp .env.example .env
make setup
make test
make run
```

API 监听 `http://localhost:8000`。交互式 OpenAPI 文档位于 `/docs`。

**无需 Docker 或 Homebrew 的持久化后端。** `pgserver` 自带真实的 PostgreSQL 16 二进制与 pgvector，因此迁移和事务行为与生产环境一致：

```bash
make db-up        # 启动 PostgreSQL，保持运行并打印 URL
make migrate      # 应用初始的事件溯源表结构
make db-url       # 只打印 DATABASE_URL，供脚本和 CI 使用
```

嵌入式服务只是本地开发便利设施，不是生产部署方案。如果你已经运行 PostgreSQL 或 Docker Compose，可自行设置 `DATABASE_URL` 并跳过 `make db-up`。

**将持久化切换到 PostgreSQL。** 默认是 `PERSISTENCE_BACKEND=memory`，重启后任务会丢失。数据库启动后：

```bash
export PERSISTENCE_BACKEND=postgres
export DATABASE_URL="$(make db-url)"
make run          # 此时 /health/ready 会返回 "persistence": "postgres"
.venv/bin/aegisloop-worker   # 另一个终端：常驻 worker 领取并执行任务
```

测试会对两个后端运行同一套持久化契约；除非指向数据库，否则 PostgreSQL 分支会被跳过：

```bash
AEGISLOOP_TEST_DATABASE_URL="$(make db-url)" make test
```

```bash
# 健康检查
curl http://localhost:8000/health/ready

# 创建任务。tenant_id 与 user_id 来自服务端本地身份配置。
curl -X POST http://localhost:8000/v1/tasks \
  -H 'Authorization: Bearer local-dev-token' \
  -H 'Content-Type: application/json' \
  -d '{
    "goal": "Create a cited research report",
    "client_request_id": "demo-request-001",
    "harness_version": "h1-basic-v1",
    "model_config": {"provider": "aihubmix", "model": "deepseek-v4.1-flash"},
    "budget": {"max_tokens": 60000, "max_tool_calls": 20}
  }'

# 使用返回的任务 ID 查询任务与事件
curl http://localhost:8000/v1/tasks/TASK_ID \
  -H 'Authorization: Bearer local-dev-token'
curl 'http://localhost:8000/v1/tasks/TASK_ID/events?after=0' \
  -H 'Authorization: Bearer local-dev-token'
```

> 固定的本地 token 仅为开发适配器。请勿将 `APP_ENV=local` 或示例 token 部署到公开环境。

### 使用 Docker 启动基础设施

```bash
cp .env.example .env
docker compose up --build
# 在另一个终端，安装开发环境后执行：
.venv/bin/alembic upgrade head
```

默认 API 在脚手架开发阶段仍使用内存适配器。选择 PostgreSQL 仓储属于 D1 集成任务；运行 Docker 不会静默启用持久化执行。

## 基准测试计划

生成首轮「模型 × 脚手架」矩阵：

```bash
make matrix
# 11 个案例 × 2 个模型 × 2 种脚手架 × 3 次重复 = 132 次计划运行
```

| 模型角色 | 请求使用的模型 | 记录的版本 |
| --- | --- | --- |
| 成本敏感基线 | `deepseek-v4.1-flash` | `deepseek-v4-1-flash-260910` |
| 强能力基线 | `claude-sonnet-5` | `claude-sonnet-5` |

生成器将带有确定性运行 ID 和计划摘要的结果写入 `benchmark/results/matrix-plan.json`。初始状态只有 `PLANNED`。不会伪造成功率、延迟、成本或排名。

- **H1：** 基础 Agent 循环，固定工具，无长期记忆，无技能披露或 Artifact 外置。
- **H2：** 基准 runner 已按 `features` 接真实 `ContextBuilder`、记忆召回、技能选择、Artifact 外置与审批挂起/续跑；H1 保持无记忆/技能/外置/审批。两档的差异现在是事件与工具集差异，不再只是提示词。基准已复用生产 `TaskRunner`（注入内存事件/attempt 端口），不再维护平行循环；`execute.py` 的 FakeModel 路径仅用于校准报告与聚合，不是运行时证据。真实模型尚未重跑。
- 对比中禁用服务商托管的网页搜索与代码执行；外部动作统一走 Tool Gateway。
- 恢复、安全与重复副作用测试使用 `FakeModelProvider` 和受控工具替身，而非真实模型矩阵。
- Braintrust 是首选实验后端；Langfuse 是自托管替代方案。原始 JSON、事件与追踪仍是证据来源。

### 真实模型接入（OpenAI 兼容中转站）

`benchmark/runners/execute.py` 只跑确定性模型，用来证明管道；真实模型通过 OpenAI 兼容适配器进入同一套事件溯源。

```bash
export LLM_API_KEY=sk-...                      # 只放环境变量或 .env
export LLM_BASE_URL=https://aihubmix.com/v1    # AiHubMix 默认端点
export LLM_MODEL=deepseek-v4.1-flash-1017
export LLM_PROXY=http://127.0.0.1:7897         # 按需；国内访问 AiHubMix 通常要走代理

make check-provider    # 列模型 + 一次 chat 冒烟
make benchmark-live    # 单轮对照：goal 直给模型，无工具，写出 live-<model>.json
make benchmark-agent   # 真实工具循环：模型 → Tool Gateway → 事件 → 评分，写出 agent-<model>.json
```

两条路径的差别是“能不能证明工具链”：

- `live` 是单轮对照，只发 goal，不注入 Tool Gateway。它只能证明连接、延迟、token 与格式，6/8 用例无法评分。
- `agent` 是真实循环：每个用例只暴露自己声明的工具，工具调用经 `McpGateway` 的注册表、权限控制器与幂等执行器，每次模型结果和工具结果都作为事件提交，最后用 `state_hash` 固化。评分读已提交事件，8/8 用例都有可观测信号。

评分口径是“可观测步骤比例”，不是主观质量分：每个用例列出若干检查项（是否调用了某个工具、是否产出 artifact、最终答案是否引用、是否先审批再写），按通过比例计分。`h1` 允许纯文本答案，`h2` 要求严格的 JSON 工具协议并给出完成标准与预算，两者的差值就是 harness 本身的贡献。

一次实测（`flint-v1.1-free` / `h1-basic-v1`，8 例）：8 例全部有分，`completed=5 / incomplete=1 / failed=2`，均分 0.5417，平均 3.1 步、7.1 个事件。失败的两例是模型返回空消息，1 例工具链全做完但没给收尾答案。明细在 `benchmark/results/agent-*.json` 与 `benchmark/reports/agent-*.json`（本地，不入库）。

限制照实写：默认预算 5 次工具调用加 1 次收尾；模型必须遵守 JSON 协议（`h1` 放宽为纯文本可接受）；弱模型仍可能空响应或反复调同一工具。中转站也可能用 HTTP 200 返回“免费额度已用完”的提示，runner 记为 `QUOTA_EXHAUSTED`；429 若属每日额度用尽则直接失败，不做分钟级退避重试。

参见 [`benchmark/README.md`](benchmark/README.md)。

## 项目结构

```text
aegisloop-runtime/
├── src/aegisloop/
│   ├── api/                 # FastAPI 组装、身份依赖与 8 组路由
│   ├── application/         # 任务、审批、计划、投递、触发器与端口
│   ├── core/                # 配置与共享设置
│   ├── domain/              # Task/Event/Plan/Delivery 模型、状态机与脱敏
│   ├── execution/           # Runner、WorkerPool、租约、Reaper、常驻 daemon
│   ├── harness/             # Planner、上下文构建、工具派发与观察回灌
│   ├── infrastructure/      # 持久化、Artifact、模型适配器与类型化文件工具
│   ├── mcp/                 # MCP 协议、注册表与网关
│   ├── memory/              # 长期记忆契约
│   ├── observability/       # OpenTelemetry 初始化
│   ├── security/            # 身份、RBAC 判定与默认拒绝策略
│   ├── skills/              # BM25 选择、清单与渐进式披露
│   └── tools/               # 幂等与请求哈希
├── benchmark/
│   ├── cases/               # 受控任务定义与语义 case fixture
│   ├── graders/             # DeepEval 适配、数据集与三态评分
│   ├── runners/             # 可复现的模型 × 脚手架矩阵
│   ├── results/             # 生成的原始证据
│   └── reports/             # 生成的对比报告
├── demo/                    # 五个端到端镜头与外部 SIGKILL 脚本
├── web/                     # 运行时控制台单页
├── scripts/                 # 环境自检、长稳、压测与公开扫描
├── migrations/              # PostgreSQL 迁移链 0001–0015
├── tests/
│   ├── unit/                # 领域与应用行为
│   ├── contract/            # 事件存储语义
│   ├── recovery/            # 租约与 fencing token 行为
│   ├── security/            # scope、所有权与 RBAC 判定
│   └── integration/         # HTTP API 与 PostgreSQL 集成
├── docs/                    # 架构、ADR、证据与实施路线图
└── .github/workflows/       # 可复现的 CI
```

## API 接口

| 方法 | 路径 | 当前行为 |
| --- | --- | --- |
| GET | `/health/live` | 存活探针 |
| GET | `/health/ready` | 就绪状态与当前持久化适配器 |
| GET | `/v1/info` | 项目与脚手架版本 |
| POST | `/v1/tasks` | 创建任务；若已存在则幂等返回 |
| GET | `/v1/tasks/{id}` | 查询自己拥有的任务 |
| GET | `/v1/tasks/{id}/events?after=seq` | 增量读取事件 |
| GET | `/v1/tasks/{id}/stream` | SSE 事件流，支持 `after` 与 `Last-Event-ID` 游标续读 |
| GET | `/v1/tasks/{id}/trace` | 单任务 span 因果链，只认终态事件 |
| GET | `/v1/memories?limit=n` | 读取当前用户的记忆（`tasks:read`） |
| DELETE | `/v1/memories/{id}` | 遗忘自己的记忆，保留无正文墓碑（`tasks:write`） |
| POST | `/v1/tasks/{id}/cancel` | 取消任务或请求取消 |
| POST | `/v1/tasks/{id}/approvals` | 为挂起任务发起审批 |
| POST | `/v1/approvals/{id}/decision` | 审批通过或拒绝，创建人不得自批 |
| POST | `/v1/approvals/{id}/consume` | 消费已批准的审批并按批准动作续跑 |
| POST | `/v1/plans` | 提出计划级审批对象 |
| GET | `/v1/plans?limit=n` | 按租户列出计划；审批人看全租户，其他角色只看本人 |
| GET | `/v1/plans/{id}` | 查询计划状态与回填结果 |
| POST | `/v1/plans/{id}/decision` | 计划批准或拒绝 |
| POST/GET/DELETE | `/v1/triggers` | interval/once 触发器的创建、列表与删除 |
| GET | `/v1/authz/me` | 当前主体的有效角色与动作 |
| GET | `/v1/authz/roles` | 角色目录（owner/auditor 且持 `audit:read`） |
| GET/POST/DELETE | `/v1/authz/grants`、`/v1/authz/grants/{tenant_id}` | 租户角色授权的查询、写入与撤销 |
| GET | `/v1/usage` | 按租户与日期区间读取 token、工具调用与成本 |
| GET | `/v1/tenants/{id}` | 读取本租户配置与配额 |
| POST | `/v1/tenants` | 创建租户（需 `tenants:admin`） |
| PUT | `/v1/tenants/{id}/quota` | 更新配额，变更入审计链 |
| GET | `/v1/audit` | 读取本租户审计链 |
| GET | `/v1/audit/verify` | 验证审计链完整性，返回首个断点 |
| GET | `/v1/benchmark-runs` | 列出 `benchmark/reports/*.json` 的摘要，按 `generated_at` 倒序 |
| GET | `/v1/benchmark-runs/{run_id}` | 读取完整报告；未列出的 id 返回 404 |
| POST | `/v1/benchmark-runs` | 执行适配器未实现前返回 501 |

## 开发

```bash
make test          # pytest
make lint          # Ruff 静态检查与格式检查
make matrix        # 生成确定性的基准测试计划
make benchmark     # 用确定性模型跑 132 组（3 次重复），写出溯源结果与聚合报告
make demo          # 五个真实 Worker 镜头：正常、恢复、越权、重复副作用、审批门禁
make kill-demo     # 从外部 SIGKILL 一个 Worker，验证租约回收与续跑
make soak          # 30 分钟长稳，周期注入崩溃、竞争与重复投递
make scan          # 扫描当前树与 Git 历史中的凭据、路径与私有标识
```

演示需要本地 PostgreSQL 已启动并完成迁移：

```bash
make db-up         # 终端 1，保持运行
make migrate       # 终端 2
make demo
```

全新 clone 的完整步骤与实测结果见 [`docs/soak.md`](docs/soak.md)。

初始与后续迁移建出的表包括 `tasks`、`task_events`、`task_attempts`、`tool_invocations`、`checkpoints`、`outbox`、`memories`、`approvals`、`audit_log`、`tenants`/配额与计量表、`message_delivery`、`plan_requests`、`authz_grants`（迁移 `0001`–`0018`）。生产适配器必须让事件追加、状态更新与 Outbox 写入处于同一事务；内存适配器有意不承诺这些保证。

## 设计文档

- [文档索引与阅读顺序](docs/README.md)
- [权威技术计划](docs/technical-plan.md)
- [执行与验证手册](docs/execution-playbook.md)
- [环境基线与启动说明](docs/environment.md)
- [路线图与阶段状态](docs/roadmap.md)
- [实际验证结果](docs/verification-log.md)
- [演示与长稳执行记录](docs/soak.md)
- [架构与执行语义](docs/architecture.md)
- [ADR 0001：事件溯源运行时](docs/adr/0001-event-sourced-runtime.md)
- [ADR 0002：评估平台](docs/adr/0002-evaluation-platform.md)
- [ADR 0003：生态吸收边界](docs/adr/0003-ecosystem-adoption.md)
- [ADR 0004：RBAC-lite 与授权裁决](docs/adr/0004-rbac-lite.md)
- [ADR 0005：DeepEval 只作评分指标库](docs/adr/0005-deepeval-grader.md)
- [第三方参照与吸收清单（open-go-work）](docs/reference-open-go-work.md)
- [规模化评估与暂缓项](docs/evidence/scale-up-assessment.md)

## 贡献与安全

参见 [CONTRIBUTING.md](CONTRIBUTING.md)。请勿公开发布包含密钥、私有数据集或敏感追踪的 issue；应使用 [SECURITY.md](SECURITY.md) 中的流程。

## 许可证

[MIT](LICENSE) © 2026 AegisLoop Runtime 贡献者
