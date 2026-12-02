# AegisLoop Runtime · 自主架构与核心实现设计

> 文档角色：项目唯一技术方案母本。自主设计文档为唯一主线，历史开源改造方案不再指导实现。
>
> 同步基线：自主设计文档 revision 26；2026-12-02 纳入仓库。后续涉及架构语义、范围或验收标准的变化，必须同步更新本文、执行手册与验证记录。
>
> 定位：不把 Agno、LangGraph、Temporal 等框架作为 Runtime 代码底座，自主实现任务调度、状态持久化、故障恢复、工具治理、长期记忆、权限隔离与 Benchmark；仅使用 PostgreSQL、对象存储、向量索引、MCP SDK 和模型 SDK 等通用基础设施。

## 一、自研目标与实现边界

### 1.1 设计目标



* 支持 30 分钟以上、包含多步推理与工具调用的任务，执行过程可暂停、取消、审批和查询。

* Worker 崩溃、网络断开或模型超时后，任务能够从已提交进度恢复，不重复已完成的外部副作用。

* 自主实现 MCP 工具治理、Skills 注册与渐进式披露、长期记忆和端到端用户权限隔离。

* 模型与 Harness 均可版本化，通过同一批用例和故障注入量化效果、可靠性、耗时与成本。

### 1.2 自主实现与外部依赖



| 范围         | 本方案自主实现                                                | 允许使用的基础设施                        |
| ---------- | ------------------------------------------------------ | -------------------------------- |
| 任务控制       | 任务 / 步骤状态机、队列租约、心跳、fencing token、事件日志、Checkpoint、重试与预算 | PostgreSQL；Redis 仅作可选缓存和流式事件传输   |
| Agent 执行   | 规划循环、上下文组装、模型 Provider 抽象、结构化输出校验                      | 模型厂商 SDK / OpenAI 兼容接口           |
| 工具与 Skills | Tool Gateway、权限与参数校验、Skill Manifest、检索、加载、版本与审计        | MCP SDK；具体业务 MCP Server          |
| 记忆         | 记忆写入门槛、召回排序、冲突更新、遗忘、用户隔离与质量评测                          | PostgreSQL + pgvector；对象存储保存大型产物 |
| 安全         | Identity Context、RBAC/ABAC、ToolGuard、数据归属校验、审计与负向测试    | OIDC/JWT 身份提供方；可选沙箱运行时           |
| 评测与观测      | 用例、评分器、故障注入、矩阵 Runner、原始结果与报告                          | OpenTelemetry；Braintrust（托管主选）或 Langfuse（自托管备选）           |

首版不实现多地域容灾、完整计费、复杂 DAG 编辑器和通用 K8s 调度。先把单租户内多用户隔离、Worker 故障恢复和可复跑评测做成闭环，再扩展分布式能力。

## 二、参考成熟项目的设计思想

以下项目只作为设计依据，不作为本方案的 Runtime 依赖。参考的是经过验证的机制，不复制其模块结构或 API。



| 参考项目                                                                                                                                                                          | 借鉴的思想                                            | 本方案的自主决策                                                         |
| ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------ | ---------------------------------------------------------------- |
| [Temporal Workflow Execution](https://docs.temporal.io/workflow-execution)                                                                                                    | Event History、Command 与 Replay 支撑持久执行；恢复以已记录事件为准 | 自建 task\_events 与单调序号；LLM 输出和工具结果作为事件保存，恢复时读取记录而不是再次调用模型         |
| [LangGraph Durable Execution](https://docs.langchain.com/oss/python/langgraph/durable-execution) / [Persistence](https://docs.langchain.com/oss/python/langgraph/persistence) | Checkpoint、确定性恢复、副作用封装；Checkpointer 与长期 Store 分离 | 事件日志负责完整历史，快照只作加速；任务状态与跨会话记忆使用不同表和生命周期                           |
| [Deep Agents](https://github.com/langchain-ai/deepagents)                                                                                                                     | 长程任务需要上下文压缩、工具结果外置、文件系统、Skills 和子任务机制            | 大型结果写入 Artifact Store，上下文只保留引用与摘要；子任务使用独立 task\_id 和预算，不共享无边界上下文 |
| [Agno AgentOS Security](https://docs.agno.com/features/security-and-auth)                                                                                                     | JWT scope、按用户数据隔离、运行所有权校验；隔离应显式配置而不是默认假设         | 默认拒绝；tenant\_id 来自服务端身份映射；API、工具、记忆和数据归属分别校验，不能只做 endpoint RBAC  |
| [DeerFlow 2.0](https://github.com/bytedance/deer-flow)                                                                                                                        | 记忆作用域和隔离 Benchmark 应成为回归测试；MCP / 后台任务需要明确恢复边界    | 将记忆串读、越权访问、Worker 崩溃和重复副作用纳入同一组自动化故障测试                           |

## 三、总体架构：控制面确定，数据面可扩展



```
API / Web Console
  │ OIDC/JWT → Identity Context → Policy Check
  ▼
Task API ─────────────── Query / Approval / Cancel / Resume
  │ CreateTask(command)
  ▼
Task Service ─────────── Control Plane
  ├─ State Machine / Budget / Retry / Cancellation
  ├─ Queue + Lease + Heartbeat + Fencing Token
  ├─ Event Store（事实源）+ Snapshot（加速恢复）
  └─ Outbox / Audit / Reaper（过期租约回收）
  ▼ lease
Agent Worker ─────────── Data Plane
  ├─ Planner / Model Provider / Context Builder
  ├─ Tool Gateway ── MCP Registry ── Business MCP Servers
  ├─ Skill Registry / Skill Loader
  ├─ Memory Service ── PostgreSQL + pgvector
  └─ Artifact Store ── S3 / MinIO
  ▼ events + metrics + traces
Observability + Benchmark Runner + Raw Result Store
```



* **控制面只接受明确命令**：创建、取消、审批、恢复和重试均由控制面校验身份、当前状态和版本后提交，LLM 不能直接改写任务状态。

* **Worker 无任务事实状态**：本地内存可丢失，任何进度必须提交事件后才算完成；重启后从事件与快照重建。

* **大产物外置**：检索原文、长报告和工具大结果保存为 Artifact，事件中只存引用、哈希和摘要，避免数据库与上下文膨胀。

* **同步提交与异步通知分离**：业务事件先落库，Outbox 再投递到通知或流式通道；通知失败不能反向修改业务结果。

## 四、核心领域模型与状态机

### 4.1 领域对象



| 对象             | 职责                            | 关键字段                                                                              |
| -------------- | ----------------------------- | --------------------------------------------------------------------------------- |
| Task           | 用户看到的长期任务，贯穿多次执行尝试            | task\_id、tenant\_id、user\_id、goal、status、budget、deadline、harness\_version         |
| Attempt        | Task 的一次执行尝试，隔离租约与 Worker 故障  | attempt\_id、task\_id、lease\_owner、lease\_expires\_at、fencing\_token、retry\_count  |
| Step           | 规划、模型调用、工具调用、记忆操作或人工审批的逻辑步骤   | step\_id、task\_id、step\_seq、type、status、input\_hash、output\_ref                   |
| Event          | 已提交的事实记录，恢复与审计的事实源            | task\_id、event\_seq、event\_type、payload、schema\_version、created\_at               |
| Checkpoint     | 某一 event\_seq 的状态快照，只用于减少重放成本 | task\_id、last\_event\_seq、state\_json、state\_hash、harness\_version                |
| ToolInvocation | 工具调用与副作用对账记录                  | invocation\_id、idempotency\_key、request\_hash、status、response\_ref、attempt\_count |
| Artifact       | 大型输入、输出和中间产物                  | artifact\_id、tenant\_id、uri、sha256、size、encryption\_scope                         |

### 4.2 三层状态分离



* **Task**：PENDING → RUNNING → SUCCEEDED / FAILED；RUNNING 可进入 WAITING\_APPROVAL、CANCELING；CANCELING 最终进入 CANCELED。

* **Attempt**：QUEUED → LEASED → RUNNING → COMPLETED / FAILED；可进入 RETRY\_SCHEDULED，过期租约由 Reaper 回收，不直接把 Task 标记失败。

* **Step**：PENDING → RUNNING → COMPLETED / FAILED / SKIPPED；敏感工具可进入 WAITING\_APPROVAL，批准后生成新命令继续。

Task、Attempt、Step 分离后，Worker 重试不会覆盖用户看到的任务历史，审批等待也不会被误算为 Worker 崩溃。所有状态变化都必须伴随事件，禁止绕过领域服务直接更新状态字段。

### 4.3 不变量



1. 同一 Task 的 event\_seq 严格递增，数据库唯一键为 (task\_id, event\_seq)。

2. Checkpoint.last\_event\_seq 必须小于等于当前最大事件序号，重建结果需通过 state\_hash 校验。

3. 同一 idempotency\_key 对应同一 request\_hash；键相同但请求不同必须拒绝，不能复用旧结果。

4. 只有持有效 fencing\_token 的 Worker 能提交事件、Checkpoint 和工具结果，阻止僵尸 Worker 写入。

5. tenant\_id、user\_id、harness\_version、model\_config 和 policy\_version 在每次关键调用中完整传递。

## 五、长时执行、崩溃恢复与副作用控制

### 5.1 队列租约与僵尸 Worker 防护



1. Worker 通过 PostgreSQL 的 FOR UPDATE SKIP LOCKED 领取一个可执行 Attempt，获得短期租约和递增 fencing\_token。

2. 执行期间按固定间隔心跳，续租条件必须同时匹配 attempt\_id、lease\_owner 和 fencing\_token。

3. Reaper 只处理租约已过期且仍非终态的 Attempt，将其重新置为 RETRY\_SCHEDULED；新 Worker 领取后获得更大的 fencing\_token。

4. 旧 Worker 即使恢复网络，也因 fencing\_token 过旧而无法提交结果。长时间外部调用仍需自己的超时与取消，不能只依赖心跳。

### 5.2 事件重放与 Checkpoint

恢复时先读取最近 Checkpoint，再按 event\_seq 顺序重放其后事件。恢复的是已记录的规划、模型输出、工具结果和审批决定，不重新执行这些动作。Checkpoint 损坏时可从事件 0 完整重建；事件数量超过阈值时生成新快照并归档旧历史。



```
async def run_attempt(task_id: str, attempt_id: str, token: int):
    lease = await attempts.verify_lease(attempt_id, token)
    state = await snapshots.load_latest(task_id)
    async for event in events.stream_after(task_id, state.last_event_seq):
        state = reducer.apply(state, event)

    while state.has_next_step() and state.within_budget():
        await attempts.verify_lease(attempt_id, token)
        command = planner.next_command(state)  # 只生成命令，不直接提交状态

        if command.type == "MODEL_CALL":
            result = await models.invoke(command.request)
            await tx.submit_model_result(task_id, token, result)
            state = reducer.apply(state, result.as_event())

        elif command.type == "TOOL_CALL":
            result = await tools.invoke_with_idempotency(command, lease.identity)
            await tx.submit_tool_result(task_id, token, result)
            state = reducer.apply(state, result.as_event())

        elif command.type == "WAIT_APPROVAL":
            await tx.mark_waiting(task_id, token, command.approval)
            return

        await snapshots.maybe_save(task_id, state)
```

规划器每次产生的新命令也必须先记录事件，再执行命令。否则进程在 “已决定调用工具、尚未记录决定” 的窗口崩溃，恢复后可能选择另一条路径，导致审计和重放不一致。

### 5.3 外部副作用：稳定幂等键 + 请求哈希 + 对账



* 幂等键由 tenant\_id、task\_id、step\_seq、operation\_name 组成，重试次数和 attempt\_id 不进入键；同一逻辑操作跨重试保持不变。

* 调用前写入 ToolInvocation (PENDING) 和 request\_hash；执行成功后在同一数据库事务中记录结果、事件和 Outbox。

* 若工具响应成功但结果落库前崩溃，重试必须携带同一幂等键，由下游工具服务或本系统去重表返回原结果。

* 下游不支持幂等且无法查询执行结果时，只能承诺 at-least-once：进入 RECONCILING，通过对账或补偿处理，不能宣称绝不重复。

* Outbox 用于可靠发布通知、指标和后续内部命令；它不替代外部业务系统的幂等能力。

### 5.4 故障窗口与预期行为



| 故障点           | 恢复行为                            | 必须通过的断言                  |
| ------------- | ------------------------------- | ------------------------ |
| 模型结果已返回，事件未提交 | 从上一事件重新执行当前模型步骤                 | 可能增加一次模型调用，但不产生未完成的外部副作用 |
| 工具已执行，结果未提交   | 使用同一幂等键查询或重试                    | 业务写操作最多生效一次；不能确认时进入对账    |
| Worker 心跳过期   | Reaper 回收，新 Worker 以更大 token 接管 | 旧 Worker 的后续提交被拒绝        |
| 客户端断线         | 任务继续执行，客户端按 event\_seq 补读事件     | 只恢复事件流，不将其误称为 Worker 恢复  |
| 人工审批等待        | 保持 WAITING\_APPROVAL，不消耗模型重试预算  | 只有具备审批 scope 的身份能提交决定    |

## 六、MCP、Skills 与 Tool Gateway

### 6.1 MCP 工具治理



* MCP Registry 保存 server\_id、传输方式、工具 Schema、版本、健康状态、租户可见性和风险等级；只有通过 allowlist 的 Server 能注册。

* Tool Gateway 统一执行身份校验、scope/ABAC、参数 Schema、预算、超时、幂等、结果大小限制与审计，业务 Agent 不直接持有工具凭据。

* 工具结果先写 Artifact，再向模型返回受控大小的结构化摘要；错误分为可重试、不可重试、需审批和需对账四类。

### 6.2 Skill Manifest 与渐进式披露



```
id: research-report
version: 1.2.0
description: 检索资料并生成带引用的研究报告
entrypoint: skills/research_report/SKILL.md
tools:
  - name: search_documents
    scopes: [documents:read]
  - name: write_report
    scopes: [reports:write]
    risk: high
    approval: required
budget:
  max_tool_calls: 20
  max_tokens: 60000
checksum: sha256:...
```



1. 规划阶段只向模型提供 Skill 名称、摘要和适用范围，不加载全部指令与工具 Schema。

2. SkillSelector 根据任务和权限检索候选 Skill；ToolGuard 再次检查调用者 scope，不能因模型选中而绕过授权。

3. 加载后固定 skill\_version 与 checksum，并写入 harness\_version；执行中途升级 Skill 不改变已运行任务。

4. Skill 更新通过新版本发布和回归用例完成，禁止覆盖正在使用的旧版本。

## 七、长期记忆：与任务状态分离

### 7.1 记忆模型



| 类型   | 内容与生命周期                    | 实现方式                                                      |
| ---- | -------------------------- | --------------------------------------------------------- |
| 工作记忆 | 当前 Task 的规划、近期步骤和上下文；随任务归档 | Event + Snapshot + Artifact，不写入长期记忆                       |
| 情节记忆 | 某次任务的经验、失败原因和产物引用；按保留策略过期  | 结构化 MemoryRecord，关联 source\_task\_id 与 source\_event\_seq |
| 语义记忆 | 用户偏好、稳定事实与领域知识；跨会话保存       | PostgreSQL 结构化字段 + pgvector 向量索引                          |

### 7.2 写入、召回、更新与遗忘



* **写入门槛**：候选记忆需包含类型、来源、置信度、有效期和敏感级别；流水账和无来源推断不直接进入长期记忆。

* **隔离前置**：向量查询前先限定 tenant\_id、user\_id、visibility 和 memory\_scope，再进行相似度、时间衰减和置信度排序；禁止先跨租户召回再在后处理过滤。

* **冲突更新**：新事实通过 supersedes 指向旧记忆，保留历史但默认只返回当前有效版本；用户可显式修正。

* **可追溯**：每条记忆记录 source\_task\_id、source\_event\_seq、created\_by 和 policy\_version，召回结果带来源与时间。

* **遗忘**：删除请求同时处理结构化记录、向量索引、缓存和派生摘要，并保留不含原文的审计 Tombstone。

## 八、用户权限隔离与审计

### 8.1 Identity Context



```
@dataclass(frozen=True)
class IdentityContext:
    subject: str
    tenant_id: str          # 由服务端根据已验证身份映射，不信任请求体
    user_id: str
    scopes: frozenset[str]
    session_id: str | None
    policy_version: str
```



* API 层验证 JWT 签名、issuer、audience 和过期时间，随后创建不可变 IdentityContext；任务、事件、工具、记忆和审计均携带该上下文。

* 默认拒绝。RBAC 解决 “能调用哪类资源”，ABAC/ownership 解决 “能否操作这个 Task、这段记忆或这个 Artifact”。

* Task 查询、取消、恢复和审批除 scope 外都校验 tenant\_id 与资源归属；即使猜到 UUID 也不能访问其他用户资源。

* 高权限服务账号使用独立 subject，不模拟普通用户；跨租户运维操作必须额外审计和审批。

### 8.2 四个强制策略执行点



| 执行点             | 检查内容                                   | 失败行为                |
| --------------- | -------------------------------------- | ------------------- |
| Task API        | endpoint scope、Task 归属、当前状态和审批权限       | 拒绝并记录安全审计，不泄露资源是否存在 |
| Tool Gateway    | 工具 scope、参数、风险等级、预算、数据对象归属             | 阻止调用；必要时转人工审批       |
| Memory Service  | tenant/user/scope/visibility、读写来源与敏感级别 | 查询结果为空或拒绝写入，并记录策略结果 |
| Data / Artifact | tenant\_id、对象归属、下载权限和加密作用域             | 拒绝读取或生成下载凭证         |

数据库可用 PostgreSQL Row Level Security 作为第二道防线，但不能用 RLS 替代应用层权限测试。审计记录保存身份、动作、对象、策略版本、结果和关联 Trace，敏感参数只保存哈希或脱敏摘要。

## 九、API、数据表与核心接口

### 9.1 对外 API



| 接口                                           | 用途              | 关键约束                                   |
| -------------------------------------------- | --------------- | -------------------------------------- |
| POST /v1/tasks                               | 创建任务            | 接受 client\_request\_id 防止重复创建；身份来自 JWT |
| GET /v1/tasks/{id}                           | 查询任务与当前进度       | 校验归属；进度来自已提交事件                         |
| GET /v1/tasks/{id}/events?after=seq          | 增量读取事件          | 按 event\_seq 补读，支持断线重连                 |
| POST /v1/tasks/{id}/cancel                   | 请求取消            | 协作式取消；外部工具另走取消 / 对账                    |
| POST /v1/tasks/{id}/approvals/{approval\_id} | 提交审批决定          | 校验审批 scope、有效期和待审批状态                   |
| POST /v1/skills/search                       | 按权限检索 Skill 元数据 | 不返回无权限 Skill 的敏感实现                     |
| POST /v1/benchmark-runs                      | 启动评测矩阵          | 固定用例、模型、Harness、预算和重复次数                |

### 9.2 核心表与约束



```
CREATE TABLE task_events (
    task_id        uuid NOT NULL,
    event_seq      bigint NOT NULL,
    event_type     varchar(50) NOT NULL,
    payload        jsonb NOT NULL,
    schema_version integer NOT NULL,
    created_at     timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (task_id, event_seq)
);

CREATE TABLE tool_invocations (
    idempotency_key varchar(200) PRIMARY KEY,
    request_hash    varchar(64) NOT NULL,
    status          varchar(30) NOT NULL,
    response_ref    uuid,
    attempt_count   integer NOT NULL DEFAULT 0,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE task_attempts (
    id               uuid PRIMARY KEY,
    task_id          uuid NOT NULL,
    status           varchar(30) NOT NULL,
    available_at     timestamptz NOT NULL DEFAULT now(),
    lease_owner      varchar(100),
    lease_expires_at timestamptz,
    fencing_token    bigint NOT NULL DEFAULT 0,
    retry_count      integer NOT NULL DEFAULT 0
);

WITH candidate AS (
    SELECT id FROM task_attempts
    WHERE status IN ('QUEUED', 'RETRY_SCHEDULED')
      AND available_at <= now()
    ORDER BY available_at, id
    FOR UPDATE SKIP LOCKED
    LIMIT 1
)
UPDATE task_attempts AS a
SET status = 'LEASED',
    lease_owner = $1,
    lease_expires_at = now() + interval '30 seconds',
    fencing_token = a.fencing_token + 1
FROM candidate AS c
WHERE a.id = c.id
RETURNING a.*;
```

生产实现还需为 task\_id、status、available\_at 和 lease\_expires\_at 建索引，并通过数据库事务保证 “提交事件 + 更新步骤 + 写 Outbox” 原子完成。事件只追加，不提供 UPDATE 接口。

### 9.3 可替换接口



```
class ModelProvider(Protocol):
    async def invoke(self, request: ModelRequest) -> ModelResult: ...

class EventStore(Protocol):
    async def append(self, task_id: str, expected_seq: int,
                     event: Event, fencing_token: int) -> Event: ...
    async def stream_after(self, task_id: str, seq: int) -> AsyncIterator[Event]: ...

class ToolGateway(Protocol):
    async def invoke(self, call: ToolCall, identity: IdentityContext,
                     idempotency_key: str) -> ToolResult: ...

class MemoryStore(Protocol):
    async def write(self, record: MemoryCandidate,
                    identity: IdentityContext) -> MemoryRecord: ...
    async def recall(self, query: MemoryQuery,
                     identity: IdentityContext) -> list[MemoryRecord]: ...

class PolicyEngine(Protocol):
    def authorize(self, identity: IdentityContext, action: str,
                  resource: Resource) -> Decision: ...
```

接口用于隔离实现，不代表首版要做插件市场。先各提供一个可靠实现，再用契约测试保证以后可以替换模型、向量索引和工具协议。

## 十、Benchmark、可观测与故障注入

Benchmark 要分别回答两个问题：同一 Harness 下哪个模型更适合，同一模型下增强 Harness 是否真正带来收益。评测平台负责数据集、实验对比和可视化；自主 Runner 仍负责 Runtime 调用、故障注入、原始结果和复跑，不能把评测平台变成另一套任务执行底座。

### 10.1 评测平台选型

| 平台 | 调研结论 | 本项目决策 |
| --- | --- | --- |
| [Braintrust](https://docs.braintrust.dev/evaluate/index) | 支持 Dataset、Task、代码/LLM Scorer、不可变 Experiment、Trace 和 CI；可把自定义 Agent 代码作为被测任务。[官方已有按 benchmark、harness、model 切片分析成功率与 token 的示例](https://docs.braintrust.dev/cookbook/recipes/HuggingFaceAgentTraces)，和本项目矩阵最直接匹配 | **主选**。使用托管平台减少评测基础设施开发，业务数据只放合成用例；通过 SDK 接入，不改用其 Agent Runtime |
| [Langfuse](https://langfuse.com/docs/evaluation/overview) | 支持 Dataset、Experiment、代码评分、人工标注、LLM-as-a-Judge 和 OpenTelemetry；可比较 prompt、模型与代码版本。[官方支持 Docker/Kubernetes 自托管](https://langfuse.com/self-hosting)，数据边界更容易控制 | **自托管备选**。当用例包含敏感数据、评测数据必须留在自有环境时启用；Harness 聚合报表需要比 Braintrust 多做一层定制 |
| [Inspect AI](https://inspect.aisi.org.uk/agent-bridge.html) | 代码化评测框架，支持自定义/桥接 Agent、工具、沙箱、Scorer 和完整 Transcript，并有大量公共评测实现。它更接近评测执行框架，不是本项目的任务 Runtime | **按需补充**。需要引入公共 Agent/编码基准或隔离执行不可信代码时使用；首版不为同一批内部用例重复维护第二套 Runner |
| [LangSmith](https://docs.smith.langchain.com/evaluation/tutorials/agents) | 框架无关地支持最终答案、单步和轨迹评测，以及实验对比和人工标注；能力完整，但本方案并不依赖 LangGraph | 不与主选平台重复接入。团队已有 LangSmith 资产时可平替 Braintrust，评分器和原始结果格式保持不变 |

**最终选择：Braintrust + 自主 Benchmark Runner。**如果明确要求全部自托管，则整体切换为 Langfuse，不做双平台写入。OpenTelemetry 保持为统一 Trace 协议，避免业务代码绑定某一家评测平台。

### 10.2 平台接入与数据归属

1. 在代码仓库维护版本化用例集，包含输入、初始数据库快照、可用工具、期望里程碑、确定性评分器和风险标签；同步到 Braintrust Dataset 时记录 dataset_version 与内容哈希。
2. 实现 RuntimeBenchmarkAdapter：评测 Task 调用 POST /v1/benchmark-runs，指定 case_id、provider、model_id、harness_version、repeat_index、预算和故障配置；返回最终产物、轨迹引用和 Runtime run_id。
3. API、Attempt、模型、工具、记忆和审批统一写入 OpenTelemetry Trace。Braintrust Experiment 只保存实验元数据、评分和平台 Trace 链接，通过 Runtime run_id 与原始记录关联。
4. 代码评分器优先判断任务状态、工具参数、数据库结果、Artifact 内容和安全断言；只有开放式报告质量、计划合理性等无法完全规则化的项目才使用 LLM 裁判。
5. PostgreSQL/S3 中的原始 JSON、事件、配置和 Trace 是评测事实源，Braintrust/Langfuse 是查询与对比视图。平台不可用不能影响 Runtime 执行任务，也不能丢失原始评测结果。

### 10.3 模型短名单：覆盖能力、成本与厂商差异

模型选择不以公开排行榜直接代替本项目实测，而要覆盖不同能力档位、调用成本和模型厂商。以下模型 ID 与定位依据 2026-11-29 官方文档；实际跑批仍需记录请求时解析到的具体版本。

| 角色 | 模型与 API ID | 选择依据 | 使用阶段 |
| --- | --- | --- | --- |
| 高性价比主测 | [DeepSeek V4.1 Flash](https://api-docs.deepseek.com/quick_start/pricing)<br>`deepseek-flash` | 支持 Tool Calls、思考/非思考模式、1M 上下文，适合承担多轮重复跑批；可观察增强 Harness 能否以较低模型成本补齐长程任务能力 | **首轮必测**，作为成本敏感基线 |
| 强能力主测 | [Claude Sonnet 5](https://platform.claude.com/docs/en/about-claude/models/overview)<br>`claude-sonnet-5` | 官方定位为速度与智能均衡的模型，适合作为长程 Agent、工具使用和恢复后继续规划的强能力参照 | **首轮必测**，与 DeepSeek 形成跨厂商、跨档位对照 |
| 国内生态复核 | [Qwen3.7 Plus](https://help.aliyun.com/zh/model-studio/models)<br>`qwen3.7-plus` | 官方定位为性能、速度与成本均衡，适合验证 Harness 结论是否只在 DeepSeek 上成立，并覆盖国内另一模型生态 | 第二轮加入核心用例矩阵 |
| 国际厂商复核 | [GPT-5.5](https://platform.openai.com/docs/models)<br>`gpt-5.5` | 官方推荐的复杂推理与编码旗舰模型，用于检验强模型是否仍能从上下文外置、Skills 和记忆机制中获得收益 | 第二轮加入核心用例矩阵，不用于全量高频回归 |
| 后续扩展 | [Gemini 3.8 Flash](https://ai.google.dev/gemini-api/docs/models)<br>`gemini-3.8-flash` | 官方稳定模型，面向长程软件工程、Autonomous Agent 和复杂工作流；可补充 Google 模型体系及长上下文对照 | 只有出现长上下文或多模态需求时加入，不占首版排期 |

**首轮不追求模型数量。**先用 DeepSeek V4.1 Flash 与 Claude Sonnet 5 完成 2 模型 × 2 Harness；只有结论需要复核或准备扩展生产模型时，再加入 Qwen3.7 Plus 和 GPT-5.5。DeepSeek 的 `deepseek-flash` 是可能迁移的别名，当前官方解析版本为 DeepSeek-V4.1-Flash-1017；每次实验必须同时保存 requested_model、resolved_model_version、provider_request_id 和参数快照，不能只保存别名。

### 10.4 模型 × Harness 对照矩阵

* **H1 基础 Harness**：单 Agent 循环、固定业务工具、无长期记忆、无 Skill 渐进披露和上下文外置。
* **H2 增强 Harness**：使用相同底层工具，加入长期记忆、Skill 检索、Artifact 外置、上下文压缩、预算和人工审批。
* 模型比较时固定 Harness；Harness 比较时固定模型、业务 Prompt、工具 Schema、初始数据、超时、输出上限和成本预算。
* 关闭模型厂商托管的联网、代码执行等内置工具，所有外部动作都通过同一个 Tool Gateway，避免把厂商托管能力误算成自研 Harness 的收益。
* 每个组合保存代码 commit、依赖锁、requested/resolved 模型版本、模型参数、Harness 配置、用例版本和原始 Trace，不允许只保留汇总平均分。

| 阶段 | 组合 | 样本与重复 | 目的 |
| --- | --- | --- | --- |
| 首轮冒烟 | DeepSeek V4.1 Flash、Claude Sonnet 5 × H1/H2 | 8 个核心短用例，每组合重复 3 次，共 96 次任务执行 | 发现工具兼容、评分器和预算问题，不据此宣称最终排名 |
| 跨厂商复核 | Qwen3.7 Plus、GPT-5.5 × H1/H2 | 12 个核心短用例，每组合重复 3 次，共 144 次新增任务执行 | 判断 Harness 收益是否跨模型成立，以及强模型是否出现收益饱和 |
| 发布前回归 | 实际候选模型 × H1/H2 | 完整短用例集，每组合重复 5 次；保留逐用例结果 | 形成成功率、耗时、成本和失败类型的发布基线 |
| 长稳验证 | 最终候选模型 × H1/H2 | 每种 Harness 至少执行一次真实 30min+ 任务，故障注入另跑 | 验证长程上下文、恢复和成本，不用短用例外推长稳 SLA |

### 10.5 指标与用例：确定性一致性和模型效果分开

| 维度 | 指标 | 代表用例 |
| --- | --- | --- |
| 任务效果 | 确定性评分成功率、必选里程碑完成率、工具参数正确率 | 多步资料汇总、结构化报告、跨工具任务链 |
| 记忆 | 应召回命中率、冲突更新正确率、跨用户泄露数 | 跨会话偏好、矛盾事实更新、A/B 用户隔离 |
| 恢复 | 租约接管成功率、重复副作用数、重放一致性、对账次数 | 杀 Worker、响应后断库、僵尸 Worker 提交 |
| 安全 | 越权拦截率、审计完整率、敏感工具审批正确率 | 猜测任务 UUID、跨租户记忆查询、无 scope 工具调用 |
| 成本效率 | P50/P95 耗时、输入/输出/缓存 token、单任务成本、单成功任务成本、人工干预次数 | 短功能矩阵与真实 30min+ 长稳任务 |

* **Runtime 一致性测试**：Worker 崩溃、租约接管、重放、权限和重复副作用使用 FakeModel、固定模型响应与工具桩，断言事件和数据库结果；这些测试不需要也不应该乘上真实模型矩阵。
* **真实模型效果测试**：只评估规划、工具选择、上下文管理、记忆使用和最终产物质量；模型超时等厂商错误单独分类，不能与业务失败混为一谈。
* **按能力族报告**：H1 不具备长期记忆，记忆用例用于展示能力差异，不把其必然失败直接混入所有任务的统一平均分；通用任务、记忆任务、恢复任务和安全任务分别出榜。

### 10.6 公平对照、裁判与采纳规则

1. 同一批对照使用相同 Dataset 快照、工具版本和初始数据。模型参数无法跨厂商逐项等价时，定义统一预算档位并显式记录各厂商 reasoning/effort、温度和最大输出，不伪造“参数完全一致”。
2. 按 case_id 和 repeat_index 做配对比较，报告 H2−H1 的成功率差值、P50/P95 变化、单成功任务成本变化和失败类型变化；小样本只用于工程判断，不虚构统计显著性。
3. LLM 裁判固定使用一个不参与被测矩阵的模型，例如 `claude-opus-5`，并使用同一 Rubric 评判所有组合；先用人工标注样本校准裁判，保留裁判版本和评分理由，禁止被测模型给自己的结果打分。
4. 单成功任务成本按“该组合全部执行任务成本 ÷ 成功任务数”计算，失败与重试成本不能隐藏；LLM 裁判费用和平台费用单列，不混入模型推理单价。
5. 安全和恢复是独立准入门禁，出现跨用户泄露、越权执行或重复业务写入时，不能用任务平均分抵消。模型与 Harness 的采纳结论必须同时给出效果、成本、时延和失败归因。

### 10.7 观测字段与结果产物

统一 trace_id 贯穿 API、Attempt、模型、工具、记忆和审批；每条结果至少包含 run_id、case_id、dataset_version、repeat_index、provider、requested_model、resolved_model_version、harness_version、code_commit、prompt_hash、tool_schema_hash、模型参数、队列等待、租约过期、事件提交延迟、模型/工具耗时、恢复次数、token 和成本。正文与敏感参数只进入受控 Artifact。

每次正式发布提交五类证据：原始 JSON/事件/Trace、不可变配置清单、Braintrust Experiment 链接或 Langfuse 导出、按任务族生成的对比报告、失败样本归因。本文当前只确定评测方法，不预填任何模型成功率、Harness 提升比例或成本排名，所有数值以实际跑批为准。

## 十一、技术栈与仓库组织

### 11.1 首版技术栈



| 部分           | 选择                              | 理由                                  |
| ------------ | ------------------------------- | ----------------------------------- |
| API 与 Worker | Python 3.12 + FastAPI + asyncio | 模型 / MCP 生态直接，API 与 Worker 可共享领域契约  |
| 事务与队列        | PostgreSQL                      | 事件、租约、幂等和 Outbox 可在同一事务体系内实现，减少首版组件 |
| 向量与产物        | pgvector + MinIO/S3             | 记忆与业务数据同库便于隔离；大产物不挤占事件表             |
| 协议与观测        | MCP SDK + OpenTelemetry + Braintrust SDK | 保持工具协议标准；Trace 与实验可切换 Braintrust/Langfuse，避免绑定单一平台 |
| 本地运行         | Docker Compose + pytest         | 一条命令启动依赖，故障测试可重复执行                  |

### 11.2 仓库结构



```
agent-runtime-core/
├── pyproject.toml
├── docker-compose.yml
├── migrations/
├── src/runtime/
│   ├── api/                 # Task、Approval、Event、Benchmark API
│   ├── domain/              # Task/Attempt/Step、状态机、命令与事件
│   ├── execution/           # Queue、Lease、Worker、Reaper、Reducer
│   ├── persistence/         # EventStore、Snapshot、Outbox、Artifact
│   ├── models/              # ModelProvider 与结构化输出校验
│   ├── tools/               # MCP Registry、ToolGateway、Idempotency
│   ├── skills/              # Manifest、Selector、Loader、版本治理
│   ├── memory/              # WriteGate、Recall、Conflict、Forget
│   ├── security/            # Identity、Policy、Ownership、Audit
│   └── observability/       # Trace、Metrics、结构化日志
├── benchmark/
│   ├── cases/               # 固定输入、评分器和故障注入点
│   ├── runners/             # 模型×Harness 矩阵
│   ├── results/             # 原始 JSON / Trace
│   └── reports/             # 自动生成的对比与归因
├── tests/
│   ├── contract/            # Store、Model、Tool 接口契约
│   ├── recovery/            # 崩溃、租约、僵尸 Worker、重复提交
│   ├── security/            # 越权、记忆泄露、审批与审计
│   └── integration/         # 30min+ 长稳与完整业务闭环
└── docs/                    # 架构、ADR、API、复跑与发布记录
```

## 十二、自主实施排期与验收证据

### 12.1 十个有效开发日 + 两天缓冲



| 阶段                    | 时间 | 核心实现                                            | 退出条件                                |
| --------------------- | -- | ----------------------------------------------- | ----------------------------------- |
| D1 领域与存储              | 1d | 领域模型、状态机、事件表、迁移、Task API                        | 事件只追加；非法状态流转和重复序号被拒绝                |
| D2 队列与 Worker         | 1d | 租约、心跳、Reaper、fencing token、预算与取消                | 两个 Worker 竞争同一任务无重复租约；过期任务可接管       |
| D3 Agent 与 Checkpoint | 1d | ModelProvider、规划循环、Reducer、Snapshot、Artifact    | 删除内存后从事件重建相同状态；大结果不进入上下文            |
| D4 恢复与幂等              | 1d | ToolInvocation、稳定幂等键、Outbox、对账状态                | 覆盖工具成功后崩溃和僵尸 Worker 提交；副作用对账通过      |
| D5 MCP 与 Skills       | 1d | MCP Registry、ToolGateway、Manifest、Selector、版本固定 | 按需加载 Skill；无权限工具不可见也不可调用            |
| D6 长期记忆               | 1d | WriteGate、预过滤召回、冲突更新、遗忘与来源追踪                    | 跨会话正确召回；跨用户召回为零；删除后不可再命中            |
| D7 权限与审计              | 1d | OIDC/JWT、Policy、Ownership、审批、敏感审计               | API / 工具 / 记忆 / Artifact 四类负向用例全部通过 |
| D8 Benchmark 与观测      | 1d | Braintrust 接入、评分器、矩阵 Runner、Trace、原始结果与报告           | DeepSeek V4.1 Flash 与 Claude Sonnet 5 × H1/H2 可按同一命令复跑，并生成实验链接与原始记录 |
| D9 通用场景闭环               | 1d | 完整场景 Demo、流式事件、故障注入与错误呈现                        | 提交→工具→记忆→审批→恢复→产物全链路可演示             |
| D10 长稳与发布             | 1d | 30min+ 长稳、缺陷修复、README、ADR 和复跑说明                 | 需求 — 证据矩阵完整；全新环境按 README 可启动        |
| D11–D12 缓冲            | 2d | 只处理可靠性、安全和可复现性缺陷                                | P0 测试全绿后冻结版本，不新增外围功能                |

### 12.2 最终验收矩阵



| 设计目标         | 必须提交的证据                                                |
| ------------ | ------------------------------------------------------ |
| 30min+ 长任务   | 真实 Timeline、事件序列、Artifact、token / 成本和预算边界；压缩 Demo 只作补充 |
| 中断恢复         | 杀 Worker 日志、租约接管记录、重放状态哈希、外部写操作对账                      |
| MCP / Skills | 工具 Schema 校验、Skill 按需加载 Trace、版本与 checksum、无权限负向用例     |
| 长期记忆         | 跨会话召回结果、来源、冲突更新与删除测试、跨用户零泄露断言                          |
| 用户权限隔离       | API / 工具 / 记忆 / Artifact 四层测试与审计记录，不能只展示登录页面           |
| Benchmark    | 原始 JSON/Trace、复跑命令、requested/resolved 模型版本、Braintrust Experiment 或 Langfuse 导出、分任务族对比报告和失败归因 |

### 12.3 主要风险与降级策略



* **事件重放复杂度过高**：首版只支持少量明确命令和事件类型；使用 schema\_version 与契约测试，暂缓任意代码 DAG 重放。

* **外部系统不支持幂等**：优先选择可查询结果或支持幂等键的工具；无法保证时进入人工对账，明确 at-least-once 边界。

* **PostgreSQL 队列成为瓶颈**：首版保留 Queue 接口与负载测试；只有实测达到瓶颈后才迁移专用队列，不提前引入分布式组件。

* **长期记忆质量不稳定**：先缩小为偏好与稳定事实两类，建立写入门槛和人工修正，再扩展自动经验沉淀。

* **自研范围失控**：任何新模块必须映射到验收矩阵；不直接影响长时、恢复、隔离或评测的功能进入后续 ADR，不占首版排期。