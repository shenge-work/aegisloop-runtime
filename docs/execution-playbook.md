# AegisLoop Runtime · 实施与验证手册

本文是 vibe coding 的执行入口。技术语义以 [technical-plan.md](technical-plan.md) 为准；实际结果只写入 [verification-log.md](verification-log.md)。

## 执行纪律

状态只使用：`NOT_STARTED`、`IN_PROGRESS`、`BLOCKED`、`VERIFIED`。

- 每次只推进一个阶段；前置阶段未 `VERIFIED`，不得把依赖它的能力标为完成。
- 每个阶段先写失败测试和可观察断言，再实现最小代码；禁止先生成大量实现后补一张通过截图。
- “代码写完”只能是 `IN_PROGRESS`。验证命令真实执行、结果和证据路径写入日志后，才能改为 `VERIFIED`。
- 测试失败不得通过删除断言、放宽权限、跳过故障或伪造结果消除。确需降级时，记录 ADR、影响和替代验证。
- 每阶段结束必须留下可复跑命令、测试报告、关键日志或结果文件；真实模型数据与 FakeModel 确定性测试分开。
- 公开内容不得包含公司、客户、面试背景、内部域名、真实凭据或第三方私有代码。

## 阶段总览

| 阶段 | 目标 | 当前状态 | 验证记录 |
| --- | --- | --- | --- |
| E0 | 可重复的开发环境与干净基线 | IN_PROGRESS | ENV-001、ENV-002、ENV-003、ENV-004、DOC-001、BASE-001 |
| D1 | PostgreSQL 领域存储与事务 | VERIFIED | D1-001 |
| D2 | 队列、Worker、租约与 fencing | VERIFIED | D2-001 |
| D3 | Agent 循环、Reducer、Checkpoint | VERIFIED | D3-001 |
| D4 | 工具幂等、恢复与 Outbox | VERIFIED | D4-001 |
| D5 | MCP 与 Skills 治理 | VERIFIED | D5-001 |
| D6 | 长期记忆生命周期 | VERIFIED | D6-001 |
| D7 | 权限、审批与安全审计 | VERIFIED | D7-001 |
| D8 | Benchmark 与可观测 | VERIFIED | D8-001 |
| D9 | 通用端到端演示 | VERIFIED | D9-001 |
| D10 | 30min+ 长稳与公开发布门禁 | VERIFIED | D10-001、D10-002 |
| D11–D12 | P0 加固与单任务 30 分钟 | VERIFIED | D11-001、D12-001、P0-4 |
| K1 | 内核地基：租户、配额、计量、审计链 | DONE | K1-001 |
| K2 | 风险分级、审批等待、调度与触发器 | DONE（事件触发器、审批升级暂缓） | K2-001、K2-002 |
| K3 | 可观测、远程 MCP、本地两进程压测 | DONE | K3-001～K3-003 |
| L2 | Harness 接线 | DONE | L2-001 |
| A1 | 文件工具、准入背压、BM25 选择 | DONE | A1-001～A1-003 |
| A2 | 渲染输入落事件、harness 版本 fail-closed | DONE | A2-001、A2-002 |
| O | 投递回执、计划审批、payload 脱敏、分区目录 | DONE（O-1～O-4） | O-001～O-004 |
| P1 | RBAC-lite 与 DeepEval 评分器 | DONE（RBAC 含持久化授权；DeepEval 仅 fake judge） | P1-RBAC、P1-DEEPEVAL |
| API | SSE 断点续传 | DONE | SSE-001 |

> D10 之后的阶段不再“逐阶段推进”，而是按 roadmap 的四个方向收口：长任务证据、输入/输出可重建、授权与治理、评测与规模化评估。改代码前先看 roadmap 与 `reference-open-go-work.md` 的状态列，避免重复实现已完成项。

## E0 · 环境与基线

**做什么**

1. 使用 uv 安装 Python 3.12，重建 `.venv` 并安装 `.[dev,local-db]`。
2. 获取 PostgreSQL 16 + pgvector：优先用嵌入式 `pgserver`（`make db-up`）；Docker 守护进程可用时改用 `docker compose up`。MinIO 缺失时先用本地目录桩，并在验证记录中写明替代方式。
3. 执行 Alembic 迁移，检查扩展、表和索引。
4. 运行 Ruff、pytest、Benchmark 计划生成和真实 HTTP 冒烟。

**怎么做**

- 环境安装和日常命令见 [environment.md](environment.md)。
- `.env` 只从 `.env.example` 复制，示例凭据仅限本机。
- 当前 API 的内存适配器与基础设施连通性分开验证，不因为容器启动就宣称 PostgreSQL Repository 已完成。

**如何验证**

```bash
scripts/check-env.sh
make lint
make test
make matrix
make db-up
make migrate
.venv/bin/alembic current
# 可选：Docker 可用时
docker compose ps
```

**退出条件**：Python 3.12、依赖、数据库迁移、测试和 HTTP 冒烟均有真实输出；对象存储若使用本地桩须在记录中写明；版本与所选路线写入 ENV 记录。

## D1 · 领域与 PostgreSQL 存储

**做什么**：实现 SQLAlchemy 模型、PostgreSQL TaskRepository/EventStore、事务性任务创建/取消、client_request_id 去重和事件序号约束。

**怎么做**

1. 先为 Repository/EventStore 写同一组契约测试，内存与 PostgreSQL 适配器都必须运行。
2. 在单个数据库事务中完成任务状态更新、事件追加和 Outbox 写入。
3. 用数据库唯一键和乐观版本处理并发，不在 Python 中先查后插充当并发控制。
4. API 通过配置选择适配器；默认开发模式保持明确，不静默切换。

**验证**

```bash
pytest tests/contract tests/integration/test_postgres_repository.py -q
pytest tests/unit/test_state_machine.py tests/unit/test_task_service.py -q
```

**必须证明**：重复事件序号被拒绝；相同请求 ID 返回同一任务；相同请求 ID 不同 payload 返回冲突；事务中途失败没有半提交；重启 API 后任务和事件仍存在。

**证据**：迁移版本、契约测试数量、失败事务前后行数、进程重启查询结果。

## D2 · 队列、Worker 与租约

**做什么**：实现 Attempt 领取、心跳、Reaper、取消传播和 fencing token 提交检查。

**怎么做**

1. 使用 `FOR UPDATE SKIP LOCKED` 原子领取任务。
2. 所有事件、Checkpoint 和工具结果提交都验证 attempt_id、lease_owner、fencing_token。
3. 心跳只延长有效租约；Reaper 只回收过期且非终态 Attempt。
4. 用两个真实 Worker 进程和可控时钟测试竞争与过期，不只测值对象。

**验证**

```bash
pytest tests/recovery/test_lease.py -q
AEGISLOOP_TEST_DATABASE_URL="$(make db-url)" pytest tests/recovery/test_attempt_queue.py -q
AEGISLOOP_TEST_DATABASE_URL="$(make db-url)" pytest tests/recovery/test_fenced_commit.py -q
PYTHONPATH=src .venv/bin/python scripts/lease_race.py --url "$(make db-url)" --workers 2
```

**必须证明**：100 次竞争只有一个有效租约；过期后新 Worker 获得更大 token；旧 Worker 提交全部失败；取消不会被迟到的成功结果覆盖。

## D3 · Agent、Reducer 与 Checkpoint

**做什么**：实现确定性 Reducer、规划循环、ModelProvider 接口、事件重放、Checkpoint 和 Artifact 引用。

**怎么做**

1. 先固定事件 schema、命令 schema 和 Reducer 输入输出。
2. FakeModel 通过队列返回固定响应，禁止真实模型参与重放一致性测试。
3. 新命令先落事件再执行；模型结果、工具结果和审批决定提交后才能被重放使用。
4. 大型结果写 MinIO，事件只保存 sha256、URI 和受控摘要。

**验证**

```bash
pytest tests/unit/test_reducer.py tests/recovery/test_replay.py -q
pytest tests/integration/test_checkpoint_artifact.py -q
```

**必须证明**：空状态全量重放与 Checkpoint+增量重放的 state_hash 相同；损坏 Checkpoint 可回退全量重放；大 payload 不进入事件正文。

## D4 · 工具幂等、副作用与 Outbox

**做什么**：实现 ToolInvocation 持久化、request_hash 冲突检测、稳定幂等键、工具结果缓存、Outbox 和 RECONCILING。

**怎么做**

1. 在同一事务中创建 PENDING Invocation 与调用意图事件。
2. 工具桩支持“执行成功但响应丢失”和“结果落库前进程退出”。
3. 可幂等下游返回原结果；不可确认下游进入对账，不能假装成功。
4. 事件、工具结果和 Outbox 同步提交，通知投递失败不回滚任务事实。

**验证**

```bash
pytest tests/integration/test_tool_idempotency.py -q
pytest tests/integration/test_outbox.py -q
```

**必须证明**：同一逻辑操作跨 Attempt 使用同一 key；同 key 不同参数被拒绝；外部写操作计数不增加；不可确认场景进入对账并留下审计。

## D5 · MCP 与 Skills

**做什么**：实现 MCP Registry、Tool Gateway、Skill Manifest/Selector/Loader、版本和 checksum 固定。

**怎么做**

1. 先接入一个本地可控 MCP Server，不依赖公网服务完成测试。
2. 工具列表和调用都执行 scope/ABAC；不可见不等于不可调用，两者分别测试。
3. 规划只暴露 Skill 摘要；选中后才加载指令和受权工具。
4. 运行中的任务固定 Skill 版本，发布新版本不改变既有任务。

**验证**

```bash
pytest tests/contract/test_mcp_gateway.py tests/security/test_tool_access.py -q
pytest tests/unit/test_skill_manifest.py tests/integration/test_skill_loading.py -q
```

**必须证明**：无权限工具不可见且直接调用也被拒；Schema 非法参数被拦截；按需加载 Trace 和 checksum 可查询。

## D6 · 长期记忆

**做什么**：实现 MemoryRecord 存储、WriteGate、pgvector 预过滤召回、冲突更新和遗忘。

**怎么做**

1. 使用固定 Embedding 测试向量验证语义，不让真实 Embedding 服务决定安全测试结果。
2. SQL WHERE 先限定 tenant/user/scope/visibility，再计算向量距离。
3. supersedes 保留历史但默认只返回有效版本；来源必须指向任务事件。
4. 遗忘同时处理记录、向量、缓存和派生摘要，保留无原文 Tombstone。

**验证**

```bash
pytest tests/integration/test_memory_lifecycle.py -q
pytest tests/security/test_memory_isolation.py -q
```

**必须证明**：同用户跨任务正确召回；跨用户结果为零；冲突更新只返回新事实；遗忘后即使知道 ID 也无法读取。

## D7 · 权限、审批与审计

**做什么**：接入 OIDC/JWT、生产 Policy、审批 API、Artifact 权限和安全审计。

**怎么做**

1. 本地固定身份与生产 JWT Provider 明确分离，生产模式禁止 local token。
2. JWT 校验签名、issuer、audience、expiry；tenant_id 由服务端映射。
3. 审批校验 scope、资源归属、有效期和 WAITING_APPROVAL 状态。
4. 资源不存在与无权访问采用一致的外部响应，内部审计保留差异。

**验证**

```bash
pytest tests/security tests/integration/test_approval.py -q
APP_ENV=production pytest tests/security/test_production_identity.py -q
```

**必须证明**：API、工具、记忆、Artifact 四层负向用例全通过；过期/错误 audience token 被拒；审批和越权均带 policy_version 与 trace_id。

## D8 · Benchmark 与可观测

**做什么**：实现真实模型 Provider、RuntimeBenchmarkAdapter、Braintrust 结果接入、代码评分器和报告生成。

**怎么做**

1. 先运行 FakeModel 的端到端 Runner，验证结果 schema 和评分器，再接真实模型。
2. 固定 H1/H2 的工具、预算、初始数据和用例版本；关闭 Provider 托管工具。
3. 原始 JSON、事件、配置和 Trace 先落本地受控结果区，再同步实验平台。
4. 真实模型只测质量；恢复、安全和重复副作用继续使用确定性测试。

**验证**

```bash
make matrix
pytest tests/unit/test_benchmark_matrix.py tests/integration/test_benchmark_runner.py -q
# 配置真实凭据后，先执行 24 组 smoke，再决定是否跑 96 组。
```

**必须证明**：run_id 可追踪到代码 commit、模型解析版本、Harness、原始结果和评分理由；平台不可用时原始结果仍完整；报告不把 PLANNED 当成功。

**已实现（D8-001）**：`benchmark/runners/execute.py` 用真实 `AgentLoop` 加确定性模型执行计划，逐 run 记录 commit、解析版本、Harness、raw、`state_hash` 与评分理由；评分器按里程碑、JSON Schema 与 artifact 引用判分；报告只以已执行 run 为分母并单列 `planned_unexecuted`；上传失败只降级为 `failed` 状态。32 组校准全部完成，真实模型待凭据。

## D9 · 通用端到端演示

**做什么**：使用通用调研/代码分析任务串联提交、模型、工具、记忆、审批、恢复和 Artifact，不包含任何业务品牌。

**怎么做**

1. 固定一套演示数据与工具桩，准备正常路径和故障路径两个脚本。
2. 演示事件流按序号补读，Worker kill/restart 使用真实进程。
3. 保留一份可重复运行的 DEMO.md 和预期输出，不依赖手工点页面。

**验证**

```bash
pytest tests/integration/test_end_to_end_demo.py -q
# 按 docs/demo.md 执行正常、崩溃恢复、越权和重复副作用四个镜头。
```

**必须证明**：四个镜头均可重复；事件序号无缺口；恢复前后状态哈希一致；越权和重复副作用断言可观察。

**已实现（D9-001）**：`demo/` 用真实 worker 子进程串联模型决策、MCP 工具、审批门禁、Artifact 与事件提交；`--crash-after` 硬退出后由租约过期与 reaper 触发重启，归一化状态哈希与不中断参照一致。除四个规定镜头外，另加审批门禁镜头。五个镜头与 `tests/integration/test_end_to_end_demo.py` 全部通过。

## D10 · 长稳与发布门禁

**做什么**：执行真实 30min+ 任务，整理 Timeline、成本、失败归因、README 和全新环境复跑。

**怎么做**

1. 长稳任务至少跑一次真实模型路径，故障注入另行执行，不用 sleep 冒充复杂任务。
2. 全新 clone 按 README 安装并运行，记录任何缺失步骤。
3. 扫描凭据、内部地址、公司/客户信息和私有代码来源。
4. P0 缺陷清零后冻结版本；缓冲期不增加外围功能。

**验证**

```bash
make lint
make test
git diff --check
# 执行环境检查、长稳脚本和公开内容扫描，并保存输出。
```

**已实现（D10-001）**：`scripts/soak.py` 按轮次注入崩溃、租约竞争与重复投递，墙钟只控制时长；首轮 3050 个任务出现 10 次失败，根因是 Worker 从全局队列领取任意 attempt 并 `complete` 别人的任务，修复为定向领取 `claim_task(task_id, ...)`；`scripts/scan_public.py` 扫当前树与全部历史 0 命中；全新 clone 通过 `make setup/db-up/migrate/test/demo` 复跑；`make soak/scan/demo` 已进 Makefile。

**退出条件**：技术方案验收矩阵逐项有证据；全新环境可复跑；CI 成功；公开内容无已知敏感信息；未实现能力仍在 README 明确列出。

## 每轮 vibe coding 的输出模板

```text
工作项：D<阶段>-<编号>
目标：
修改文件：
前置测试与失败原因：
实现摘要：
执行命令：
真实结果：
证据路径：
遗留问题：
状态：IN_PROGRESS / BLOCKED / VERIFIED
```

只有“真实结果”和“证据路径”齐全，才允许将总览状态改为 `VERIFIED`。
