# AegisLoop Runtime · 自主架构与核心实现设计

> 文档角色：项目唯一技术方案母本。自主设计文档为唯一主线，历史开源改造方案不再指导实现。
>
> 同步基线：自主设计文档 revision 38；2026-12-03 纳入内核校准（第十三节）、执行内核接线（第十四节）、风险分级审批（第十五节）、调度/触发器（第十六节）、可观测性（第十七节）、远程 MCP 传输（第十八节）、本地两进程压测（第十九节）、类型化文件工具（第二十节）、准入背压（第二十一节）、BM25 skill 选择（第二十二节）、渲染输入落事件（第二十三节）、harness 版本 fail-closed（第二十四节）、RBAC-lite 收口（第二十五节）与生态吸收 P0 落地（第二十六节）。后续涉及架构语义、范围或验收标准的变化，必须同步更新本文、执行手册与验证记录。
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

## 十三、内核校准：租户、计量与可信审计（K1–K3）

> 2026-12-03 纳入。设计原文、逐条差距与验收断言见 [runtime-kernel-redesign.md](runtime-kernel-redesign.md)。

### 13.1 职责模型：五纵三横

Runtime 的能力面是五条纵向职责（Memory/State、Tool Registry、Scheduler、Permission、Observability），但可托管性来自三条横向切面：**Tenancy（谁在用）、Metering（用了多少）、Audit（做过什么）**。

横向三条由内核统一提供，五条能力只消费，不允许各自实现身份校验、各自记账、各自写审计。

分层：

- **L0 Kernel**：KernelContext、Tenant/Quota、Meter、AuditChain、PolicyBundle。
- **L1 五能力**：现有模块，改为消费内核。
- **L2 Harness**：Planner、ContextBuilder、ToolDispatcher、Observer、Terminator（当前缺口，K3 前完成接线）。

### 13.2 KernelContext

`IdentityContext` 扩展为 `KernelContext`，新增 `trace_id` 与 `request_id`。所有公开入口（API、Worker、Trigger、Benchmark Runner）只接受 `KernelContext`；`tenant_id` 只能来自服务端解析，不得从请求体读取。

### 13.3 计量：提交时记账

- 每次外部消耗（输入/输出 token、工具调用、存储字节、墙钟）产生一条 `MeterEvent`。
- `MeterEvent` 必须与同任务的业务事件在同一事务写入；不存在"有消耗、无事件"。
- 事件保存 `unit_price_micros` 单价快照与 `price_version`；金额由 projection 用 `quantity × unit_price_micros` 计算，单价调整不追溯历史。
- `usage_ledger` 是按 `(tenant_id, day)` 的 projection，可从 `meter_events` 全量重建；账本只增不改。

### 13.4 审计链

- `audit_log` 增加 `chain_seq`、`prev_hash`、`entry_hash`，按 tenant 分链。
- `entry_hash = sha256(prev_hash || canonical(entry))`，创世 `prev_hash` 为 64 个 0。
- `GET /v1/audit/verify` 返回链完整性结论与首个断点；策略变更、配额变更、审批决策、授权拒绝全部入链。
- 允许存在链外历史行（升级前的旧审计），验证结果如实报告 `unchained_entries`，不伪装为完整。

### 13.5 租户与三层预算

| 层 | 检查点 | 失败语义 |
| --- | --- | --- |
| Quota | 创建任务前 | `QuotaExceeded`，4xx，不产生 Attempt |
| Budget | 每个 step 前（现有 `domain/budget.py`） | `BudgetExhausted`，任务失败 |
| Ledger | 每次提交时累计 | 只对账，不阻断 |

租户是一等对象：`tenants`（plan、isolation_mode、status）与 `tenant_quotas`（并发、日任务数、月 token、月成本）。`isolation_mode` 首版统一为 `shared-schema`，行级隔离由 `tenant_id` 强制校验保证。

### 13.6 新增表与接口

表：`tenants`、`tenant_quotas`、`meter_events`、`usage_ledger`；`audit_log` 增三列。

接口：

| 方法 | 路径 | 行为 |
| --- | --- | --- |
| GET | `/v1/tenants/{id}` | 读取本租户配置与配额 |
| POST | `/v1/tenants` | 创建租户（需 `tenants:admin`） |
| PUT | `/v1/tenants/{id}/quota` | 更新配额，变更入审计链 |
| GET | `/v1/usage` | 按租户与日期区间汇总用量与成本 |
| GET | `/v1/audit` | 读取本租户审计条目 |
| GET | `/v1/audit/verify` | 验证审计链完整性 |

### 13.7 新增不变量

1. 除身份解析层外，任何模块不得读取请求体中的 `tenant_id`。
2. 每条 `MeterEvent` 与同任务业务事件同事务；回滚后两者都不存在。
3. `usage_ledger` 可从 `meter_events` 重建，且重建值与聚合值一致。
4. 审计链任一历史行被修改，`verify` 必须在首个断点处报告失败。
5. 配额超限的任务不会被创建，返回 4xx 且无 Attempt、无事件。
6. 记忆召回必须同时满足 `tenant_id` 与 `user_id` 匹配。
7. 每条任务终态记录必须包含 `runtime_version`、`harness_version`、`policy_version`。

### 13.8 分期与退出条件

| 阶段 | 交付 | 退出条件 |
| --- | --- | --- |
| K1 | KernelContext、租户与配额、同事务计量、usage ledger、审计链与 verify | 两租户并发跑同一 fixture 账本可对到单条事件；篡改一行审计 `verify` 报断点；超配额返回 4xx 且无 Attempt |
| K2 | PolicyBundle 与风险分级、审批升级、cron/event 触发器、priority/run_at、租户公平性、取消传播 | 单租户灌 200 任务时另一租户 P95 排队不超过基线 1.5 倍；审批超时自动升级并有审计 |
| K3 | step 级 span、metrics、trace↔benchmark 关联、远程 MCP transport、多机压测 | 任一失败任务可由一个 trace_id 还原完整因果链；两机三 Worker 无重复副作用 |

计费发票、支付通道、跨区域容灾、可视化 DAG 编辑器、K8s 原生调度进入明确的"暂不做"清单，不占主线。

## 十四、执行内核接线：Harness（L2）

K1 解决的是"能不能托管"，L2 解决的是"它到底有没有在循环"。此前的 `TaskRunner` 每个 attempt 只发一次模型请求，模型返回后的文本直接拼成 `TASK_SUCCEEDED`；工具 schema、历史观察、记忆都不进 prompt，工具命令只能落到 `TASK_FAILED`。这一节把四件事固定下来：上下文怎么装、命令怎么解析、工具怎么发、失败怎么记。

### 14.1 四个边界

| 组件 | 职责 | 明确不做 |
| --- | --- | --- |
| `ContextBuilder` | 组 system 提示、目标、按事件重建的 transcript、可见工具清单与预算快照；按字符预算裁剪 | 不判断授权，只格式化调用者已获准看到的工具 |
| `Planner` | 把一次模型输出解析成唯一命令：`final` / `tool` / `invalid` | 不补全、不猜测缺失的工具名或参数 |
| `ToolDispatcher` | 名字解析、稳定幂等键、经 `McpGateway` 调用并回传结果 | 不自建授权；隐藏工具在网关处仍会被拒并审计 |
| `TaskRunner` | 单步循环、事件提交、计量事件、终态与失败码 | 不做计划分解，不并行执行多个工具 |

### 14.2 单步序列

1. 读取 `stream_after(task_id, 0)`，用 Reducer 重建 `TaskState`，同时用 `transcript_from_events` 重建对话。
2. 预算检查（`max_tokens`）后组装请求：`messages` + `tools`。
3. 调用模型，结果与用量一次性提交为 `MODEL_RESULT_COMMITTED`；同一事务写入模型计量事件。
4. `Planner` 解析该结果：
   - `final`：提交 `TASK_SUCCEEDED`。
   - `invalid`：以 `UNKNOWN_ACTION` 失败，不尝试"看懂"模型意图。
   - `tool`：进入第 5 步。
5. 工具预算检查，解析绑定（全名优先，唯一短名次之），以 `tenant|task|step_seq|tool` 生成幂等键，经网关执行。
6. 工具结果与 `tool_call` 计量事件同事务提交为 `TOOL_RESULT_COMMITTED`，observation 追加进 transcript，回到第 1 步。
7. 步数上限仍未结束则 `STEP_LIMIT_REACHED`。

### 14.3 transcript 只能从事件重建

Reducer 有意不保存 observation 正文，`StepRecord` 只留 `output_ref` 与摘要。因此 worker 重启、换机、重放时，上下文不能来自进程内变量。`transcript_from_events` 从 `MODEL_RESULT_COMMITTED.inline`、`TOOL_RESULT_COMMITTED.inline.result` 还原模型发言与工具观察；正文被 offload 到 Artifact 时退化为占位引用。这条约束保证"同一事件序列得到同一 prompt"。

### 14.4 授权语义：用准入时的身份，不用 worker 的余权

`TASK_CREATED` 现在额外记录 `user_id` 与创建时授予的 `scopes`。执行时 `_identity_for(state)` 只带这两项，不读取 worker 进程的凭据。于是：

- `bindings_for(identity)` 只投影该身份可见的工具，prompt 里不会出现"看得见但调不动"的工具；
- 网关仍按 `required_scope` 与租户/用户归属二次校验，拒绝写审计链；
- 提权只能发生在创建任务时，执行期无法自我扩权。

### 14.5 幂等与重放

工具键只由 `(tenant_id, task_id, step_seq, tool_name)` 决定，`step_seq` 取该次决策提交后的 `model_calls`。若 worker 在"工具已执行、结果未提交"之间崩溃，重放会用同一键再次调用，执行器返回缓存结果而不是重复副作用；`retry_safe=false` 的工具直接转 `UNKNOWN` 等待对账。

### 14.6 失败码

| 码 | 触发 |
| --- | --- |
| `UNKNOWN_ACTION` | 模型输出无法解析成合法命令 |
| `TOOL_NOT_AVAILABLE` | 无 dispatcher、工具不在可见集、或注册表查无此工具 |
| `TOOL_FORBIDDEN` | 网关授权拒绝 |
| `TOOL_INVOCATION_FAILED` | schema 校验失败或工具执行报错 |
| `RECONCILE_REQUIRED` | 非重试安全工具的上一次结果未知 |
| `STEP_LIMIT_REACHED` | 达到 `worker_max_steps` 仍未收尾 |

### 14.7 新增不变量

8. prompt 中列出的每个工具，必须是该任务身份当时可见的工具。
9. 每个模型结果只产生一个命令；不解析出多个动作，也不隐式重试。
10. `TOOL_RESULT_COMMITTED` 只能由网关返回的结果生成，不得由模型文本伪造。
11. worker 执行工具时的权限不得高于 `TASK_CREATED` 记录的 `scopes`。

### 14.8 验收与证据

- 单元：解析（纯文本、代码围栏、缺工具名、非对象参数）、上下文裁剪与省略计数、事件重建 transcript、绑定可见性与稳定幂等键，共 10 项。
- 集成（真实 PostgreSQL）：工具结果回到下一步 prompt、计量三类单位与账本落库、无 scope 时工具不可见且任务以 `TOOL_NOT_AVAILABLE` 失败、同一步重复派发只执行一次，共 3 项。
- 全量基线：`257 passed, 1 skipped`；`ruff check` 与 `ruff format --check` 干净。

### 14.9 本阶段不做

审批等待（`WAIT_APPROVAL` 分支随 K2 风险分级一起做）、记忆 provider 注入 `ContextBuilder`、单步并行多工具、Observer span 与指标（K3）、远程 MCP transport。

## 十五、风险分级与审批等待（K2-1）

K1 有审批表和审批 API，但审批与执行是两条互不相认的线：审批请求靠人工调接口创建，决策之后任务不会醒，harness 也从不因风险停下来。这一节把"高风险动作进入审批边界"变成执行链路的一部分。

### 15.1 策略包

| 字段 | 含义 |
| --- | --- |
| `version` | 策略版本，写入审批行与审计，便于回溯"当时按哪版规则放行" |
| `approval_threshold` | `low` / `medium` / `high`；风险达到该级别即挂起等审批 |
| `default_risk` | 工具未声明风险时的兜底 |
| `overrides` | 按工具全名覆盖风险，如把 `fs.read` 降为 low |
| `denied` | 无论风险高低一律拒绝的工具名单 |

工具的风险首选在注册表里声明（`ToolDescriptor.risk`），策略包可覆盖。`DefaultPolicyEngine.assess` 先做准入（scope + 租户/用户归属），再做风险判定；准入不通过直接 `deny`，不进入风险比较，避免"用审批换权限"。

### 15.2 挂起与唤醒

1. 模型给出工具命令后，dispatcher 用 `assess_for` 取绑定与决策：`allow` 直接执行，`deny` 以 `TOOL_FORBIDDEN` 失败，`approve` 进入第 2 步。
2. 创建审批行（TTL 由 `approval_ttl_seconds` 控制，动作记为 `tool:<server>.<tool>`），提交 `APPROVAL_REQUESTED`，payload 里带 `approval_id`、工具、参数、`step_seq`、风险与策略版本；Reducer 置 `WAITING_APPROVAL` 并保存 `pending_action`。
3. worker 到此返回，不占租约、不空转。
4. 审批人调用决策接口；`ApprovalService.decide` 落库并审计后，通过 `PostgresApprovalResumer` 在同一事务内提交 `APPROVAL_DECIDED`，批准时再入队一个 attempt。
5. `APPROVAL_DECIDED` 经 Reducer 把 `pending_action` 转为 `approved_action`；新 attempt 进来后**不重新问模型**，直接消费审批并执行这条已批准的命令。
6. 执行前 `consume` 校验审批已批准、动作与 scope 一致、未过期、未用过；任一不符以 `APPROVAL_INVALID` 失败。`TOOL_RESULT_COMMITTED` 提交后 `approved_action` 清空。

这条路径保证"批准的是那一次调用"，不是"批准了这个工具"：参数与 step 号都固化在事件里，模型无法在批准后换一个调用。

### 15.3 与租约的竞争

决策可能落在 worker 尚未释放租约的窗口内。resumer 先尝试插入新 attempt；若违反"一个任务只允许一个打开 attempt"的唯一约束，则在 savepoint 内回滚该插入，把既有 attempt 重置为 `QUEUED`（清空 lease 字段，`available_at=now`）。下一次 claim 会按既有规则把 fencing token 加一，旧持有者的提交因 token 过期被拒，副作用不会重复。savepoint 是必需的：直接捕获取消会让整个事务进入 aborted 状态。

### 15.4 决策不匹配

`APPROVAL_DECIDED` 必须携带与 `pending_action` 相同的 `approval_id`。若批准的是另一条审批，任务以 `APPROVAL_MISMATCH` 失败，而不是"看起来批了就放行"。

### 15.5 新增失败码

| 码 | 触发 |
| --- | --- |
| `APPROVAL_UNAVAILABLE` | 判定需要审批，但 worker 没有装配审批服务 |
| `APPROVAL_INVALID` | 审批未批准、动作/scope 不符、已过期或已被消费 |
| `APPROVAL_MISMATCH` | 决策的 approval_id 与挂起动作不一致 |
| `APPROVAL_REJECTED` | 审批人拒绝 |

### 15.6 新增不变量

12. 需要审批的工具调用，在审批通过前不得产生任何工具调用记录。
13. 审批放行的对象是"某一步的某一次调用"（工具 + 参数 + step_seq），不是工具本身。
14. 审批消费与工具执行必须一一对应；同一条审批不能被两次执行消费。
15. 策略版本必须随审批行与审计落库，事后可回答"当时按什么规则批的"。

### 15.7 验收与证据

- 单元：策略包放行/挂起/拒绝/覆盖/阈值/缺 scope 六种判定；提示词对高风险工具标注 `requires_approval`；Reducer 的挂起、批准、拒绝、不匹配、结果清空五条分支，共 9 项。
- 集成（真实 PostgreSQL）：高风险工具挂起且零调用记录；批准后不重问模型、只执行一次并收尾；拒绝直接失败且无调用；决策撞上未释放租约时唤醒同一 attempt 且只执行一次，共 4 项。
- 全量基线：`269 passed, 1 skipped`；ruff check/format 干净。

### 15.8 本阶段未做

cron/事件触发器、priority/run_at、租户公平性、取消传播仍属 K2 其余部分；审批升级（多级审批人）与通知渠道未做，当前只有"一人决策 + 过期扫描"。

* **自研范围失控**：任何新模块必须映射到验收矩阵；不直接影响长时、恢复、隔离或评测的功能进入后续 ADR，不占首版排期。

## 十六、调度语义与触发器（K2-2）

第十五节让高风险动作能停下来等人，这一节让任务能**按优先级、按时间、按计划**开始，并且能被干净地取消。三件事都属于 Scheduler 竖线，但落在不同边界：claim 决定"下一个跑谁"，触发器决定"什么时候产生任务"，取消决定"已经排上或正在跑的任务怎么收尾"。

### 16.1 优先级、run_at 与租户公平

`Attempt` 增 `priority`（默认 0），`task_attempts` 同步加列。`TaskService.create_task` 接受 `priority` 与 `run_at`：`run_at` 写进 attempt 的 `available_at`，不进入任务事件；优先级写进 `TASK_CREATED` payload，便于事后解释排序。

claim 的排序键是三层：

1. **同租户在飞 attempt 数升序**——`LEASED`/`RUNNING` 越多越靠后，防止一个租户的积压把其他租户饿死；
2. **priority 降序**；
3. `available_at`、`created_at` 升序。

认领用 `FOR UPDATE OF a SKIP LOCKED`，只锁 attempt 行，不锁任务行；候选查询对 `tasks` 用 `LEFT JOIN`，孤儿 attempt（测试或历史数据）仍可被认领，不会因为缺任务行永久卡住。

### 16.2 取消传播

取消分两种结局，取决于"有没有 worker 真正持有这个任务"：

- `PENDING`：任务没有 worker，直接终态 `CANCELED`，并 `cancel_for_task` 丢掉排队中的 attempt；否则这个 attempt 会一直占着"一任务一打开 attempt"的唯一约束。
- `RUNNING` / `WAITING_APPROVAL`：先置 `CANCELING` 并提交 `TASK_CANCEL_REQUESTED`；**不撤销 worker 的租约**。worker 在下一步边界重读投影状态，看到 `CANCELING` 就提交 `TASK_CANCELED` 并返回，由 worker 自己完成 attempt 生命周期。若此刻没有任何打开 attempt（典型是审批挂起、worker 已退出），直接 `_finalize_cancel` 落 `CANCELED`，避免任务永远停在 `CANCELING`。

早期实现先撤销 attempt 再让 worker 观察，结果是 worker 的 fenced 提交必然失败、任务卡死；现在的顺序是"先让持租约的人收尾，没人持租约才由控制面收尾"。取消是协作式的：正在执行的单次模型/工具调用不会被强行打断，但下一次提交前一定生效。

### 16.3 触发器

`Trigger` 是租户与用户拥有的计划：`kind`（`interval` / `once`）、`interval_seconds`（下限 5 秒）、`next_run_at`、`enabled`、以及创建时的 `harness_version`、`model_config`、`budget`、`scopes`。触发器只存"怎么建任务"，不存任务本身。

- `PostgresTriggerStore.due(now, limit)` 取 `enabled AND next_run_at <= now`，按 `next_run_at` 排序；
- `advance(trigger, expected)` 用 `next_run_at = expected` 做 CAS 推进；`once` 触发后置 `enabled=false`。两个调度器同时看到同一槽位，只有一个能推进；
- `TriggerScheduler.tick` 对每个到期触发器用 `client_request_id = trigger:<id>:<next_run_at>` 创建普通任务，幂等键保证重复 tick 不会重复建任务；
- 建任务失败（如配额拒绝）只记日志并照常推进，避免一个坏计划卡住整条队列；代价是**该槽位被跳过**，这是当前明确接受的取舍。

触发任务的执行身份由触发器记录的 `scopes` 还原，不再读创建者当前权限；创建者后来被降权，已存在的计划仍按创建时的授权范围运行，直到被删除。

### 16.4 API 与装配

`POST /v1/triggers`、`GET /v1/triggers`、`DELETE /v1/triggers/{id}`，分别要求 `triggers:write` / `triggers:read`。列表按租户 + 用户过滤，删除先校验归属。`interval_seconds < 5` 在 schema 层直接 422。

daemon 新增 `trigger_poll_interval_seconds`（默认 5 秒）的 maintenance 循环；API 进程只提供 CRUD，不跑调度，避免多副本重复触发（幂等键是第二道保险）。

### 16.5 新增不变量

16. 同一租户的在飞 attempt 数必须参与 claim 排序，积压不能饿死其他租户。
17. `run_at` 之前不得被认领；`available_at` 是唯一的时间闸门。
18. 取消 `PENDING` 任务必须同时清掉其打开 attempt；取消运行中任务必须保留租约给 worker 收尾。
19. 同一触发槽位只能产生一个任务（`client_request_id` 唯一）。
20. 触发器的推进必须是 CAS，慢调度器不能把 `next_run_at` 回拨。

### 16.6 验收与证据

- 集成（真实 PostgreSQL）：优先级压过到达顺序；`run_at` 未到不可认领、到期可认领；同租户积压时另一租户的任务先被认领；取消 PENDING 即终态且无残留 attempt；运行中取消停在 `CANCELING` 且租约仍有效；worker 观察到 `CANCELING` 后提交 `TASK_CANCELED` 且不再调用模型；审批挂起任务取消直接终态；interval 触发器同一槽位只建一个任务并推进；once 触发后禁用；触发器按租户与属主隔离，共 10 项。
- API：创建/列表/删除往返，间隔下限 422，共 2 项。
- 全量基线：`281 passed, 1 skipped`；ruff check/format 干净；迁移 `0011_schedule` 已应用到开发库。

### 16.7 本阶段未做

事件触发器（`kind=event`）没有实现，当前只有时间驱动；没有 misfire 策略（停机期间错过的槽位不会补跑）、没有时区/DST 语义、没有按触发器的重试与死信；取消不中断进行中的单次模型调用，只在提交边界生效；调度仍是单进程轮询，没有分布式租约。

## 十七、可观测性：span、metrics 与 trace 关联（K3-1）

第十三节把 trace_id 塞进了内核上下文和计量事件，但没人产生 span，也没人能从 trace_id 还原一条任务的因果链。这一节补上"可观测"竖线最小闭环：**任务/步骤/工具三层 span、四类指标、一个 trace 查询入口**，并把 benchmark 的 run_id 接到同一条链上。

### 17.1 遥测对象

`observability/telemetry.py` 定义 `Telemetry`，只从全局 tracer/meter 取仪表，不持有 exporter：

| span | 父级 | 关键属性 |
| --- | --- | --- |
| `task.attempt` | 无（根） | task_id、attempt_id、tenant_id |
| `agent.step` | `task.attempt` | task_id、tenant_id、trace_id、step_seq、action、command |
| `tool.call` | `agent.step` | task_id、tenant_id、trace_id、step_seq、tool、outcome |

步骤 span 在 `TaskRunner` 里包住"一次模型决策 + 解析命令"；工具 span 在 `ToolDispatcher.dispatch` 里包住网关调用。工具 span 通过 `ContextVar` 取当前步骤的 span context，所以即使两步之间跨了异步边界，父子关系也不会丢。

未配置 provider 时，OpenTelemetry 的 ProxyTracer/ProxyMeter 让所有调用成为 no-op；测试可以注入 `InMemorySpanExporter` 与 `InMemoryMetricReader`，生产由 `configure_observability` 统一挂 OTLP。

### 17.2 指标

| 指标 | 类型 | 属性 |
| --- | --- | --- |
| `aegisloop.events` | counter | event_type |
| `aegisloop.tasks.terminal` | counter | status（succeeded/failed/canceled） |
| `aegisloop.model.calls` | counter | provider、outcome |
| `aegisloop.model.tokens` | counter | direction（input/output） |
| `aegisloop.model.latency` | histogram(ms) | provider |
| `aegisloop.step.latency` | histogram(ms) | action |
| `aegisloop.tool.calls` | counter | tool、outcome |

指标属性刻意不带 tenant_id/user_id：基数不可控，会把指标后端打爆；租户维度留在 span 与事件里，用 trace 查。

### 17.3 trace 关联

- `TASK_CREATED` 记录 `trace_id`，Reducer 写入 `TaskState.trace_id`；后续模型/工具事件、计量事件、审批行、审计条目都复用它。
- 新增 `GET /v1/tasks/{task_id}/trace`：返回 trace_id、状态、起止时间、耗时与按 `event_seq` 排好序的事件链。一个 trace_id 可还原"创建 → 模型决策 → 工具调用 → 终态"的完整因果。
- benchmark 每个用例的 `trace_id = run_id`，并写进该用例的 `TASK_CREATED` payload；结果行的 `trace_id` 与原始 payload 对得上，报告里的失败用例可以直接回查事件链。

### 17.4 配置

`configure_observability` 在配置了 `otel_exporter_otlp_endpoint` 时同时挂 span 与 metric 的 OTLP exporter（metrics 走 `PeriodicExportingMetricReader`）。API 与 daemon 都调用它；daemon 构造一份 `Telemetry` 同时交给 runner 和 dispatcher，保证工具 span 与步骤 span 属于同一套仪表。

### 17.5 新增不变量

21. 任务、步骤、工具三层 span 的 task_id 必须一致，工具 span 必须是步骤 span 的后代。
22. 同一任务的 trace_id 在事件、计量、审批、审计中必须相同。
23. 指标属性不得包含 tenant_id、user_id、task_id 等高基数字段。
24. trace 查询只返回事件链与时间，不重新推导状态；状态以投影为准。

### 17.6 验收与证据

- 单元：三层 span 的父子关系与属性；计数器/直方图落点与属性（含 token 方向、终态 status），共 2 项。
- 集成（真实 PostgreSQL）：一次"工具 → 最终答案"的执行产生 2 个 `agent.step`、1 个 `tool.call`，工具 span 的父级是步骤 span，终态指标为 succeeded、模型调用计数为 1；失败任务用固定 trace_id 经 `TaskTraceResponse` 还原出 `TASK_CREATED … TASK_FAILED` 的连续事件链，共 2 项。
- API：创建任务后 `GET /v1/tasks/{id}/trace` 返回非空 trace_id、首事件 payload 与响应一致。
- benchmark：结果 `trace_id` 等于 `run_id` 且等于 `TASK_CREATED` payload 的 trace_id。
- 全量基线：`287 passed, 1 skipped`；ruff check/format 干净。

### 17.7 本阶段未做

远程 MCP transport（仍是进程内 MCP 语义）与两机三 Worker 压测属于 K3 其余部分，未开始；日志与 trace 的关联（exemplars）、采样策略、指标看板、span 事件（exception/event）细化都未做。

## 十八、远程 MCP 传输（K3-2）

直到第十七节，MCP 只有进程内实现：`LocalMcpServer.handle` 直接调用本地 handler，没有网络、超时、鉴权，也没有"远端工具清单可能在注册后漂移"的问题。这一节把同一个 `handle` 契约搬到 HTTP JSON-RPC 上，让 registry、checksum、gateway、权限与幂等层原样复用。

### 18.1 契约复用

`registry` 的服务类型从 `LocalMcpServer` 放宽为 `McpServerLike`（`name`/`version`/`tools`/`descriptor`/`handle`）。`RemoteMcpServer` 实现同一组成员，因此：

- 注册仍计算并校验 `tools_checksum`；
- `gateway.invoke` 仍先解析固定版本、校验 scope 与参数 schema，再走 `ToolExecutor` 的幂等层；
- `ToolDispatcher` 与 planner 看到的绑定不变。

远端多出来的只有传输层：httpx 客户端、超时、Bearer token、幂等键。

### 18.2 发现与字段映射

`RemoteMcpServer.discover` 调 `tools/list` 取工具清单，把 MCP 的 camelCase 字段映射到内部描述符：

| MCP 字段 | 内部字段 | 缺省 |
| --- | --- | --- |
| `name` / `description` | 同名 | 必填 / 空 |
| `inputSchema` | `input_schema` | `{"type":"object"}` |
| `requiredScope` | `required_scope` | `tools:call` |
| `risk` | `risk` | `medium` |

远端工具默认风险为 `medium` 而不是 `low`：网络边界外的实现不由本仓库审计，策略包可以再按全名覆盖。

### 18.3 调用

`tools/call` 发送标准 MCP 参数（`name`、`arguments`），另加 `_meta.idempotencyKey` 与 `Idempotency-Key` 请求头；有 token 时附加 `Authorization: Bearer`。返回结果按以下顺序归一：

1. `structuredContent` 是对象 → 直接作为 observation；
2. `content` 里第一项带 `json` 对象 → 取该对象（与本地 server 的返回形状一致）；
3. 其它形状原样返回，交给模型读取。

**每次调用前重新拉一次 `tools/list` 并比对 checksum**：远端清单在注册后变化时返回 `-32001`，gateway 将其转为工具调用失败，而不是悄悄执行一个没被审过的工具。代价是每次调用多一次 list 往返；这是正确性优先的明确取舍。

### 18.4 失败语义

| 场景 | 结果 |
| --- | --- |
| 连接失败 / 超时 / 非 2xx | `RemoteTransportError`，HTTP 层返回 `-32000`，工具调用失败 |
| 响应不是合法 JSON-RPC | 同上，不把半截响应当成功 |
| 远端 `tools/list` 为空 | 启动即失败，不注册空服务 |
| 注册后清单漂移 | `-32001`，拒绝调用 |
| 远端业务错误 | 原样透传 JSON-RPC error，gateway 转 `ToolInvocationError` |

### 18.5 装配

`REMOTE_MCP_SERVERS` 是 JSON 数组（`name`、`version`、`url`、可选 `token`），worker 启动时逐条 discover + register，失败即启动失败（fail closed）。daemon 持有一个 `httpx.AsyncClient`（`REMOTE_MCP_TIMEOUT_SECONDS`，默认 10 秒），关闭时一并释放。API 进程不挂远端工具，工具只在 worker 侧执行。

### 18.6 新增不变量

25. 远端工具与本地工具走同一条 registry → gateway → executor 路径，不得绕过 scope 或幂等。
26. 远端清单 checksum 在注册后变化时，调用必须失败，不得使用漂移后的定义。
27. 远端调用必须带超时；没有超时的网络调用不允许进入执行链。
28. 远端 token 只从配置/环境读取，不写进工具描述、事件或日志。

### 18.7 验收与证据

- 单元（ASGI 上的真实 HTTP 序列化）：发现读取 camelCase 字段与默认风险；调用同时带 Bearer 与幂等头、归一 `content[].json`；注册后清单漂移返回 `-32001`；HTTP 503 抛 `RemoteTransportError`；`tools/list` 响应可 JSON 序列化；registry 校验 checksum 并拒绝错误 checksum；配置解析挂载成功且坏 JSON 报 `Conflict`，共 7 项。
- 全量基线：`293 passed, 1 skipped`；ruff check/format 干净。

### 18.8 本阶段未做

没有实现 MCP 的 SSE / streamable-HTTP 会话、`initialize` 握手与 capability 协商、服务端推送、工具变更订阅；也没有 mTLS、重试/熔断与按租户的远端工具白名单。多机压测仍未开始。


## 十九、本地两进程压测（K3-3）

多机压测原本是 K3 的收尾项，但当前只有一台开发机。与其用"等第二台机器"把内核证据拖成口头承诺，不如先用同一台机器上的两个独立 worker 进程 + 真实 PostgreSQL 复现最关键的一层：**多个进程同时认领、执行、提交，副作用仍只发生一次**。这一节只证明进程级并发与数据库租约/幂等层的咬合，不等同于跨主机、网络分区或长时间压测。

### 19.1 负载模型

新增 `FakeToolCallingProvider`（`infrastructure/models/fake.py`），作为压测专用的确定性步进器，而不是质量基准：

- 若 transcript 里还没有 `[result from `，返回一次 `runtime.echo` 调用，参数 `text=load:<task_id>`；
- 若已经出现工具结果，返回 `final_answer`；
- 决策只看已提交的事件重建出的 transcript，不保留本地状态。同一任务被重放、换进程或从 checkpoint 重启，都会做出相同决策。

任务在 `model_config={"provider":"fake_tool"}` 中显式钉住该 provider；daemon 的 `build_model` 增加对应分支。每个任务因此固定为两步：一次模型决策 + 一次工具调用 + 一次最终答案。

### 19.2 运行器

`scripts/load_two_workers.py` 负责整条压测链路：

1. 默认清空开发库（`--keep-data` 可关闭）；这是破坏性操作，只允许对开发库执行。
2. 起 2 个 `aegisloop.execution.worker` 子进程，每个 `WORKER_CONCURRENCY=2`；环境为 `PERSISTENCE_BACKEND=postgres`、`LLM_PROVIDER=fake_tool`、`LEASE_SECONDS=10`、`HEARTBEAT_INTERVAL_SECONDS=3`、`STEP_TIMEOUT_SECONDS=5`、`WORKER_POLL_INTERVAL_SECONDS=0.2`、`TRIGGER_POLL_INTERVAL_SECONDS=60`。
3. 先投 1 个 warmup 任务，等两个进程完成 import、连接与首轮认领，再清库；这样测到的排队延迟不把 Python 启动时间算进去。
4. 投 40 个任务：两个租户交替、`tools:call` scope、`priority=i%3`、`trace_id` 与 `client_request_id` 均为 `load-<run>-<i>`，预算 `max_tokens=2000`/`max_tool_calls=2`。
5. 轮询 `tasks` 终态；任一 worker 提前退出立即失败。完成后发 `SIGINT` 让两个进程优雅收尾，再从数据库汇总报告。

报告写到 `docs/load-two-workers.json`，字段包括：终态分布、wall time 与吞吐、`TASK_CREATED → TASK_STARTED` 的排队延迟 p50/p95/max、每任务事件数下限、attempts 上限、各 `lease_owner` 的任务数、工具调用数/状态/最大 `attempt_count`。

### 19.3 判定口径

压测不是"跑完就算"，脚本内置断言，任一不满足即非零退出：

- 40 个任务全部 `SUCCEEDED`，不允许把失败混进成功率；
- 工具调用恰好 40 次、全部 `SUCCEEDED`，`attempt_count=1`；
- 每任务至少 1 条 `TOOL_RESULT_COMMITTED`、恰好 2 条 `MODEL_RESULT_COMMITTED`、恰好 2 条 `PROMPT_RENDERED`（与模型调用一一对应）；
- 每任务 attempts 上限为 1；
- 至少两个不同的 `lease_owner` 实际认领到任务。

这些断言把"两个进程并发"落到数据库可见的三件事：谁执行了、执行了几次、副作用发生了几次。

### 19.4 实测结果

2026-12-03，同一台开发机，嵌入式 PostgreSQL，2 worker × 2 并发，40 任务：

| 指标 | 结果 |
| --- | --- |
| 终态 | `SUCCEEDED` 40 / 40 |
| wall time / 吞吐 | 0.566s / 70.7 任务/秒 |
| 排队延迟 | p50 232.47ms，p95 338.84ms，max 342.78ms |
| 认领分布 | worker-0 20，worker-1 20 |
| 工具调用 | 40 次，全部 `SUCCEEDED`，最大 `attempt_count=1` |
| 每任务 attempts | 1 |

排队延迟主要来自 200ms 的 worker 轮询间隔与 40 个任务的瞬时投递，不代表调度器本身的开销；吞吐只说明这条最小链路能跑通，不是容量数字。

### 19.5 新增不变量

29. 同一任务在多进程下只允许产生一次工具副作用；`tool_invocations.attempt_count` 必须为 1。
30. 同一任务在无故障压测中只允许有一次 attempt；出现 takeover 即视为租约或 fencing 有问题。
31. 每个任务必须有且只有一次工具结果、两次模型结果；少一条都说明循环没有走完。
32. 压测报告必须来自数据库汇总，不得由客户端计数代替。

### 19.6 验收与证据

- 压测命令：`.venv/bin/python scripts/load_two_workers.py --database-url "$URL" --tasks 40 --report docs/load-two-workers.json`；退出码 0，报告落盘。
- 报告断言全部通过；`docs/load-two-workers.json` 保留本次 run id 与时间戳。
- 新增 4 项单元用例：报告汇总、重复工具执行被拒、单 owner 被拒、百分位取整；全量 `297 passed, 1 skipped`（原 293）；ruff check/format 干净。

### 19.7 本阶段未做

没有真的第二台主机，因此不覆盖跨机时钟、网络分区、连接池争用与跨机重试；没有在压测中注入 SIGKILL/暂停，因此崩溃接管下的"最多一次"仍由已有恢复测试单独证明；`FakeToolCallingProvider` 不评估模型质量、token 成本与真实延迟；40 个任务、1 秒级窗口也不构成容量结论。持续压测、混合负载、故障注入与两机三 Worker 仍属于后续工作。

## 二十、类型化文件工具（A1-1）

ADR 0003 拒绝 `bash` 作为工具：它把读、写、删、网络和执行混成一个无界能力，per-tool 策略无法落到具体动作。A1-1 用四个类型化工具替代最小文件面：`read_file`、`write_file`、`patch`、`search_files`。它们和 `echo`/`now` 注册在同一个本地 MCP server，走同一条 registry → gateway → idempotency → 事件回填路径。

### 20.1 根约束

`FileTools` 只接受相对路径，解析顺序是：

1. 拒绝空路径与绝对路径；
2. `(root / raw).resolve(strict=False)`，先展开 `..` 与所有已存在的 symlink；
3. 结果必须 `relative_to(root)`，否则返回 `{"error":"path_out_of_root"}`。

因此 `../../etc/passwd`、指向根外的 symlink、以及根内 symlink 再跳到根外，都在同一处被拒绝。错误是结构化结果而不是异常：模型能看到"越界"这个事实，但拿不到目标内容。

### 20.2 大小与写入

- 单文件上限 `file_tool_max_bytes`，默认 1 MiB；读写和 patch 都检查，超限返回 `file_too_large`，不截断。
- `write_file` 先建父目录、再在同目录写临时文件并 `os.replace`，避免半截文件；返回路径、字节数、sha256 与 `created`。
- `patch` 要求 `old_text` 精确匹配；多处匹配默认返回 `patch_ambiguous`，显式 `replace_all=true` 才全替换；替换后再次检查大小上限。
- `search_files` 只遍历根内普通文件，跳过超限文件与非 UTF-8 内容，按 `路径:行号:内容` 返回，默认最多 20 条，可调到 100。

### 20.3 治理位置

- 四个工具都要求 `tools:call` scope；缺 scope 在 gateway 入口即 `Forbidden`，并写审计。
- `read_file` 与 `search_files` 声明 `risk=low`，`write_file` 与 `patch` 声明 `risk=high`。默认策略阈值是 high，所以写类调用在 `ToolDispatcher.assess_for` 得到 `approve`，进入既有的 `WAITING_APPROVAL` → 批准 → 固化动作执行路径；读类调用不付审批成本。
- 工具定义参与 server checksum；任何字段变化都会让已注册版本失效，而不是悄悄替换。

### 20.4 配置

| 配置 | 默认 | 含义 |
| --- | --- | --- |
| `FILE_TOOL_ROOT` | `.` | 所有文件工具的唯一根；daemon 启动时解析 |
| `FILE_TOOL_MAX_BYTES` | `1048576` | 单文件读写上限 |

### 20.5 新增不变量

33. 文件工具的每个路径必须在 symlink 展开后仍位于配置根内；越界不得读取、写入或搜索。
34. 单文件超过上限必须拒绝，不得截断后继续。
35. 写类工具必须是 high risk，并复用现有审批与幂等路径；不得新增旁路。
36. `search_files` 的结果只通过 `TOOL_RESULT_COMMITTED` 回填，不直接进入模型上下文。

### 20.6 验收与证据

- 新增 7 项单元用例：写入/读取与哈希、`../../` 越界、symlink 越界、1 MiB+1 拒绝、patch 歧义与 `replace_all`、搜索格式、写工具 high risk + 缺 scope 被拒。
- 全量 `304 passed, 1 skipped`（原 297）；ruff check/format 干净。
- 手工验收命令：`pytest tests/unit/test_file_tools.py -q`。

### 20.7 本阶段未做

没有做二进制/图片读取、分块流式读、文件锁、跨进程写串行化与目录删除；`search_files` 是逐文件线性扫描，不是倒排索引。A1-2 的准入背压由第二十一节补齐；A1-3 的 BM25 skill 选择由第二十二节补齐。

## 二十一、准入与背压（A1-2）

A1-1 解决了"工具能做什么"，A1-2 解决"系统接不接新任务"。目标不是加一个万能队列，而是在现有 `SKIP LOCKED` 认领与租户配额之上补三层闸：全局在飞上限、进程内模型/工具并发上限、可观测的队列深度。三层都默认关闭，打开后不改事件语义。

### 21.1 全局在飞上限

`TaskService.create_task` 在查重与租户配额之后、写任务之前检查全局上限：

1. `count_active()` 统计 `PENDING`、`RUNNING`、`WAITING_APPROVAL`、`CANCELING` 四种非终态；
2. 达到 `worker_max_inflight` 时抛 `QueueSaturated(limit, used)`，事务回滚，不写 `tasks`、不写 `TASK_CREATED`、不入 attempt 队列；
3. API 把 `QueueSaturated` 映射为 HTTP 429，`admission.rejections` 计数加一，请求立即返回，不排队等待。

PostgreSQL 实现先执行 `pg_advisory_xact_lock(hashtext('aegisloop:admission'))` 再计数。锁持有到创建事务提交，因此两个并发创建不会都看到"还剩一个槽位"；竞态下只有一个能写入。这把锁只覆盖准入事务，不进入执行路径，不会与 `SKIP LOCKED` 认领互相阻塞。InMemory 实现只做顺序计数，仅用于单进程测试。

默认 `WORKER_MAX_INFLIGHT=0`，即不启用。原因是现有租户配额与 worker 并发已经提供基线保护，全局硬闸属于部署期容量决策；默认打开会让既有部署在无提示的情况下开始拒绝任务。生产建议按数据库连接数、模型配额与 worker 槽位显式设置。

### 21.2 模型与工具并发

`MODEL_CONCURRENCY` 与 `TOOL_CONCURRENCY` 在 daemon 启动时各建一个 `asyncio.Semaphore`，传给 `TaskRunner`：

- 模型调用在 `self._model.invoke` 外层获取模型闸；
- 工具派发在 `self._dispatcher.dispatch` 外层获取工具闸；
- 两者互不共享，一个慢工具不会占满模型槽位，反之亦然；
- 值为 0 时不建信号量，走原来的 `nullcontext()`，行为与 A1-1 完全一致。

必须明确语义：这是**进程内**上限，不是跨进程全局上限。两个 worker 进程、各自 `TOOL_CONCURRENCY=2`，系统总工具并发是 4。跨进程全局闸需要 Redis/PostgreSQL 租约或集中调度器，本阶段不做，因为它会把一次本地信号量升级成新的分布式组件，超出 A1 的"只加闸、不改语义"边界。

### 21.3 队列深度

`QueueDepthMonitor` 从 PostgreSQL 按 `tenant_id,status` 聚合四种非终态，写入 gauge `aegisloop.queue.depth`（标签 `tenant`、`status`），`publish()` 返回总数。daemon 以 `QUEUE_DEPTH_INTERVAL_SECONDS`（默认 15 秒）周期采样。

指标是进程内 OTel 传输，数值来自数据库真实计数，不是 worker 本地内存估算。状态转为终态后，对应序列在新样本中归零；不做主动删除旧标签，避免和 OTel 导出器生命周期耦合。

### 21.4 配置

| 配置 | 默认 | 含义 |
| --- | --- | --- |
| `WORKER_MAX_INFLIGHT` | `0` | 全局非终态任务上限；0 关闭 |
| `MODEL_CONCURRENCY` | `0` | 每进程模型并发上限；0 表示按 worker 槽位 |
| `TOOL_CONCURRENCY` | `0` | 每进程工具并发上限；0 表示按 worker 槽位 |
| `QUEUE_DEPTH_INTERVAL_SECONDS` | `15` | 队列深度采样间隔，必须为正 |

### 21.5 新增不变量

37. 达到全局上限时必须拒绝创建，且不得留下任务行、事件或 attempt；不得静默排队。
38. 准入计数与插入必须在同一事务内，并由跨进程锁串行化，否则上限可被并发穿透。
39. 模型与工具并发闸必须彼此独立；工具慢不得阻塞模型调用。
40. 队列深度必须来自数据库聚合，不得由 worker 本地计数推断。

### 21.6 验收与证据

- 新增 7 项用例：cap 拒绝且无副作用、0 表示无限、默认值保持基线、PostgreSQL 两个并发创建只成功一个、队列深度按租户/状态计数并 publish、HTTP 429、模型闸把两次并发调用压到峰值 1。
- 全量 `311 passed, 1 skipped`（原 304）；ruff check/format 干净。
- 前后压测：改动前 run `759b4a35`，40/40、70.7 任务/秒、p50 232.47ms、worker-0/1 各 20；改动后 run `e5ef4212`，40/40、70.7 任务/秒、p50 182.8ms、worker-0 19 / worker-1 21。默认关闭新闸，吞吐与认领分布无退化；延迟差异来自 200ms 轮询与瞬时投递，不作为改进结论。
- 证据见 `evidence/A1-002.md`，报告 `load-two-workers.json` 与改动前副本 `load-two-workers-before-a1-002.json`。

### 21.7 本阶段未做

没有跨进程的全局模型/工具闸，没有按租户的公平准入，没有 `Retry-After` 与结构化错误码响应体，没有队列深度的历史窗口与告警规则，也没有在压测中主动触发 429 的端到端场景。`worker_max_inflight` 的 InMemory 实现无跨协程原子性，只用于测试。BM25 skill 选择（A1-3）由第二十二节补齐。

## 二十二、BM25 skill 选择（A1-3）

A1-3 把"技能匹配"从关键词交集换成 BM25，并把选择结果写成事件。目标仍是可重建：同一任务、同一 roster、同一查询得到同一短名单，选择一旦提交就不再随 roster 变化。

### 22.1 索引与排序

`skills/bm25.py` 只做一件事：给定查询和一组 skill 描述，返回 `(id, score, matched_terms)`。

- 英文按小写词切分，过滤 `a/an/the/to/of/for/with` 等停用词；
- 中文按连续汉字的字符二元组切分（`总结长文档` → `总结/结长/长文/文档`），不引入分词器；
- 标准 BM25（`k1=1.5`、`b=0.75`），只保留得分大于 0 的文档；
- 排序键是 `(-score, id)`：分数相同按 `id` 升序，不依赖 roster 顺序；
- 空查询、空 roster、无词项命中都返回空列表。

### 22.2 选择与事件

`SkillSelector.select()` 返回 `SkillSelection`，包含 manifest（含 `checksum`）、`score`、`reason`、`ranker`、`matched`。`shortlist()` 保留原有的三项元数据视图，避免已有调用方被迫改协议。

`TaskRunner` 在 `TASK_STARTED` 之后、第一次模型调用之前执行一次选择：

1. 若任务已有 `SKILL_SELECTED` 事件，直接复用，不重选；
2. 每个命中的 skill 提交一条 `SKILL_SELECTED`，字段为 `skill_id`、`version`、`score`、`reason`、`ranker`，并附带 `checksum`、`description`、`matched_terms`；
3. 未命中不写事件，上下文注入一条 `[skills] 本回合无匹配 skill`；
4. 命中时上下文只放短名单元数据，正文由 `SkillLoader.load` 按 `checksum` 校验后注入 `[skill id@version]` 段。

event 是选择状态的唯一来源，`TaskState.selected_skills` 由 reducer 累积；重放或换 worker 不会重新排序，也不会把新发布的同名 skill 混进正在运行的任务。

### 22.3 Roster 与正文

`SKILL_ROSTER_PATH` 指向一个 JSON 数组，每项是 `SkillManifest` 字段。可选的 `instructions` 字段表示正文：

- 全部条目都带 `instructions` 时，启动阶段构建 `InMemorySkillPublisher`，逐条 `publish` 并比对 manifest 的 `sha256`；任何一条不匹配、缺失或类型错误都让 daemon 启动失败；
- 全部条目都不带 `instructions` 时只做选择，不注入正文；
- 混用两种形态直接拒绝，避免"有的技能能加载、有的不能"的半可用状态。

roster 在启动时读取一次，运行中不热更新；同名 skill 的新版本必须换 `version` 并重新发任务，正在运行的任务继续使用已提交的版本。

### 22.4 外部 reranker（可选）

外部 reranker 只在 `SKILL_RERANKER_ENABLED=true` 且同时提供 URL 与 key 时启用。`SkillSelector` 负责：

- 3 秒 `asyncio.wait_for` 超时，不重试；
- 任何异常或超时都回退到 BM25，并打开冷却窗口（默认 60 秒），窗口内的请求不再调用外部服务；
- 缺 URL/key 时 `HttpSkillReranker.available=false`，选择器直接跳过；
- 外部只返回 `{skill_id: score}`，选择器只对 BM25 候选重排，不允许外部服务新增候选或加载正文。

HTTP 契约是 `POST {"query", "candidates":[{id,version,description,score}]}` → `{"ranking":[{"id","score"}]}`。这是本项目的适配层，不承诺与任何特定厂商的 reranker API 兼容。

### 22.5 配置

| 配置 | 默认 | 含义 |
| --- | --- | --- |
| `SKILL_ROSTER_PATH` | 空 | roster JSON 路径；空表示不启用选择 |
| `SKILL_SHORTLIST_SIZE` | `3` | 每次最多注入的 skill 数 |
| `SKILL_RERANKER_ENABLED` | `false` | 外部 reranker 总开关 |
| `SKILL_RERANKER_URL` | 空 | reranker HTTP 端点 |
| `SKILL_RERANKER_API_KEY` | 空 | Bearer key；建议从 shell 注入 |
| `SKILL_RERANKER_TIMEOUT_SECONDS` | `3` | 单次调用超时 |
| `SKILL_RERANKER_COOLDOWN_SECONDS` | `60` | 失败后的冷却窗口 |

### 22.6 新增不变量

41. 同一查询、同一 roster 的排序必须确定；同分必须按 `id` 升序，不得按插入顺序。
42. 选择结果必须落成事件；重放、换 worker、审批后继续都不得重新选择。
43. 未命中不得写 `SKILL_SELECTED`，但必须让模型看到"本回合无匹配 skill"。
44. 正文只能经 `SkillLoader.load` 校验后注入；外部 reranker 不得新增候选、不得返回正文。
45. 外部 reranker 失败必须回退 BM25 并进入冷却，不得重试或阻塞执行。

### 22.7 验收与证据

- 新增 20 项用例：BM25 中英文与同分排序、空结果、limit、reranker 重排/异常/超时/缺 key、roster 解析与 checksum、20 条查询的固定快照、runner 选择事件顺序、重放不重复、未命中说明、正文经 `SkillLoader` 注入。
- `benchmark/cases/skill-selection.json` 固定 8 个 skill 与 20 条查询（含 2 条负例），单元测试逐条断言 top-1。
- 全量 `331 passed, 1 skipped`（原 311）；ruff check/format 干净。

### 22.8 本阶段未做

没有向量召回或语义模型，没有中文分词器，只有字符二元组；没有技能市场、热更新、版本回滚与按租户的 roster；外部 reranker 只有通用 HTTP 适配层，没有对接具体厂商；没有在真实模型上评估短名单对任务成功率的影响。A1 的三项 P0 至此完成；P1 的 RBAC-lite 已在第二十五节完成，DeepEval、E2B 与 PTC 仍未开始。

## 二十三、渲染输入落事件（A2-1）

ADR 0003 的第一条不变量是"模型看到什么必须能从事件重建"。现状只做了一半：`MODEL_RESULT_COMMITTED` 记了输出，`ContextBuilder` 每步按 24k 字符重新拼输入，所以同一事件序列能重建出"同一意图"，但重建出的字节未经校验，也回答不了"当时为什么丢了 3 条"。A2-1 在调用前补一条只记账的事件，让输入成为可核对的事实。

### 23.1 修订 14.2 的单步序列

原第 3 步"调用模型并提交 `MODEL_RESULT_COMMITTED`"拆成四步：

1. `ContextBuilder.build` 返回 `messages` 与 `omitted_steps`；`omitted_steps` 必须与写进 prompt 的 "omitted N" 同源，同一个变量算一次。
2. 计算 `prompt_sha256` 与 `tools_fingerprint`，正文按 `PROMPT_RENDER_MODE` 外置或省略。
3. 提交 `PROMPT_RENDERED`。
4. 之后才 `model.invoke`；结果仍按原逻辑提交 `MODEL_RESULT_COMMITTED`。

先记输入再调用是有意的：调用失败、超时、进程被杀时，事件里仍留有"这一次向模型发送了什么"。它是"尝试过的输入"，不是"完成的步"——因为它不进入 `TaskState`，重放不会把它当进度。

### 23.2 事件负载

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `prompt_sha256` | string | 对 `messages` 做规范化 JSON（`ensure_ascii=False`、`sort_keys=True`、`separators=(",", ":")`）后取 sha256 |
| `prompt_chars` | int | 渲染后字符数，用于对照 `context_max_chars` |
| `omitted_steps` | int | 被裁剪的历史条数，与 prompt 内提示一致 |
| `tools_fingerprint` | string | 可见工具集合指纹：`server.tool@version#checksum#risk` 排序后 sha256 |
| `tool_count` | int | 可见工具数 |
| `skills` | list | `id`、`version`、`checksum`，取自 `state.selected_skills` |
| `harness_version` | string | 与 `state.harness_version` 一致 |
| `model` | string | 本次调用的 provider/model 标识 |
| `step_seq` | int | `state.model_calls + 1` |
| `prompt_body` | object 或 uri | `inline`（小 prompt）或 `artifact_uri`（默认外置），二选一 |

正文外置复用现有 content-addressed Artifact：同一状态重复渲染自然去重，不额外占空间。

### 23.3 不改状态

- `EventType.PROMPT_RENDERED` 加入枚举；`reducer` 分支显式忽略，`state_hash` 的计算面不变。
- `projection` 不更新 `tasks` 行：任务读模型与这条事件无关。
- 计入 `events_per_task`，但**不得**计入 `model_calls`、步数上限与预算。

### 23.4 配置

| 配置 | 默认 | 含义 |
| --- | --- | --- |
| `PROMPT_RENDER_MODE` | `artifact` | `artifact` 正文外置；`inline` 小于 `inline_limit` 时内联；`hash` 只留哈希不落正文 |

`hash` 是高吞吐部署的退出阀，代价是只能校验不能重建；基准与证据场景必须用 `artifact`。

### 23.5 新增不变量

46. 每次模型调用前必须有且只有一条 `PROMPT_RENDERED`，顺序在 `MODEL_RESULT_COMMITTED` 之前。
47. 该事件不得改变 `TaskState`、`state_hash`、`model_calls` 与预算；重放不得把它当进度。
48. 同一事件前缀 + 同一 `ContextBuilder` 重建出的 messages，规范化哈希必须等于事件里的 `prompt_sha256`；不等即回归。
49. `omitted_steps` 必须与 prompt 内的省略提示同源，禁止"事件说丢 3 条、prompt 说丢 5 条"。
50. 正文外置时事件只留 `artifact_uri` 与哈希；Artifact 读回字节必须与 `prompt_sha256` 的输入源一致。

### 23.6 验收与证据

- 新增用例：同状态两次渲染同哈希；改动任一 message 哈希即变；`omitted_steps` 与提示一致；Artifact 读回一致；`hash` 模式无正文；reducer 忽略后 `state_hash` 与不含该事件的基线相同。
- 既有断言需同步：`demo` 五镜头的 `event_seqs` 与"每任务 2 条模型 + 1 条工具"事件数会因新增事件改变，属预期变更，必须连同 `docs/demo.md`、第十二节与 `benchmark` 固定夹具一起更新；`state_hash` 与 D9/D10 参考哈希必须保持不变。
- 产出 `docs/evidence/A2-001.md`，追加 `verification-log.md`，把 roadmap 的 A2-001 改为 DONE。

### 23.7 本阶段未做

不做 prompt 与上一次的 diff 视图，不做精确 token 计数（仍按 4 字符/ token 估算），不做按租户的正文留存策略，不做 Artifact 生命周期与冷存储分层。

### 23.8 实现注记（2026-12-03）

A2-001 已实现。live 路径只有 `TaskRunner`：`ContextBuilder` 产出 `omitted_steps`/`render_hash`/`tools_fingerprint`，runner 先提交 `PROMPT_RENDERED` 再调用模型；`artifact` 为默认，`inline` 仅在小 prompt 且显式开启时使用，`hash` 不落正文。未配置 ArtifactStore 的单元/soak runner 退化为内联，避免丢唯一副本。

为了让“只记账”的事件不改变状态哈希，`state_hash` 的语义面不再包含 `last_event_seq`；checkpoint 记录仍单独绑定并校验该位置。这样同一语义状态在有无 `PROMPT_RENDERED` 前缀时哈希一致，而重放仍靠连续 `event_seq` 检测缺口。历史证据如逐字节复算哈希，需按新定义重算。

`execution/loop.py` 是仅测试使用的旧路径，不接入 `PROMPT_RENDERED`；不得在 live 路径恢复两套语义。

## 二十四、harness 版本 fail-closed（A2-2）

`harness_version` 目前贯穿 API、Task、事件与 checkpoint，但 `replay._verified` 只是"版本不一致就别用 checkpoint"，执行仍会用当前代码跑旧任务。A2-2 把版本从"标签"变成"执行许可"：不匹配就明确失败。

### 24.1 判定位置与顺序

`TaskRunner._handle` 在 `_load` 之后、任何状态提交之前判定：

1. 读 `state.harness_version`；
2. 不在 `registered_harness_versions` 时直接 `_fail(attempt, "HARNESS_VERSION_MISMATCH", ...)`；
3. 在集合内则继续原来的 `PENDING → TASK_STARTED`、skill 选择与循环。

顺序很重要：必须在 `TASK_STARTED` 之前，否则失败任务会留下"已开始"的假记录。

### 24.2 与 checkpoint 的关系

`replay._verified` 的版本比较保留，它回答"这个 checkpoint 还能不能用于加速"；A2-2 回答"这个任务还能不能执行"。前者失败退化为全量重放，后者失败直接终结任务，两者不得合并成一条判断。

### 24.3 失败负载

`TASK_FAILED` 的 `failure` 带 `code=HARNESS_VERSION_MISMATCH`，并附 `pinned` 与 `registered` 两个列表，便于直接区分"配置回滚"与"任务带错版本"。

### 24.4 创建期校验（可选）

API 与触发器在创建时对 `harness_version` 做一次白名单校验，不在集合内返回 400。这是友好提示，不是安全边界——已注册集合随部署变化，所以执行期判定不可省。

### 24.5 配置

| 配置 | 默认 | 含义 |
| --- | --- | --- |
| `REGISTERED_HARNESS_VERSIONS` | `h1-basic-v1` | 逗号分隔的已注册版本；空值视为配置错误，启动即失败 |

### 24.6 新增不变量

51. 版本不匹配必须在 `TASK_STARTED` 之前失败，不得先写开始再失败。
52. 失败前不得调用模型、不得派发工具、不得消耗预算；`model_calls` 保持原值。
53. 同一时刻只允许一个注册版本可执行；不得并行运行多版本（见 ADR 0003 拒绝项）。

### 24.7 验收与证据

- 新增用例：未注册版本恢复得 `TASK_FAILED` 与对应码值；不写 `TASK_STARTED`；预算与 `model_calls` 未变；注册表为空时启动失败；已注册任务行为不变。
- 32 组确定性矩阵必须仍全绿，不得通过重跑基准掩盖回归。
- 产出 `docs/evidence/A2-002.md`，追加 `verification-log.md`，把 roadmap 的 A2-002 改为 DONE。

### 24.8 本阶段未做

不做双版本并行执行，不做旧版本实现的保留与回滚，不做按租户的版本白名单。A2 至此结束；P1 的 RBAC-lite 见第二十五节，DeepEval、E2B 与 PTC 仍未开始。


## 二十五、P1 RBAC-lite 收口（2026-12-03）

`AUTHZ_DECISION` 任务事件、固定角色继承、`AUTHZ_TENANT_ROLE_MAP` 租户授权、OIDC group 映射、`/v1/authz/me` 与 `/v1/authz/roles` 已实现。成功读取不写任务事件，避免 SSE 轮询放大；`shadow` 放行但审计底层 deny；工具每次实际调用写 allow/deny 审计。

2026-12-03 追补：原先排除在 rbac-lite-v1 之外的**角色 CRUD 与持久化授权表已落地**——`authz_grants` 表（迁移 `0015_authz_grants`）、`RoleGrantService`（同租户 owner + `audit:read` 才能写入，未知角色 409、撤销不存在 404）、`GET/POST/DELETE /v1/authz/grants`，以及启动与写入后的快照刷新。仍不做策略表达式、审批升级链与多实例授权变更的自动感知。

## 二十六、生态吸收 P0 落地（O-1/O-2/O-3/O-4，2026-12-03）

依据 [ADR 0003](adr/0003-ecosystem-adoption.md) 与 [reference-open-go-work.md](reference-open-go-work.md)。四条都只加记账与边界，不改任务语义：任何新增事件都不进 `TaskState`，`state_hash` 与既有基线哈希不变。

### 26.1 投递回执（O-1）

`message_delivery` 表一条出站消息一行（`outbox_id`、`task_id`、`topic`、`status`、`attempts`、`attempted_at`、`delivered_at`、`last_error`、`in_reply_to`），迁移 `0012_delivery_receipts`。`OutboxDispatcher` 在调用 sink 前写 `DELIVERY_ATTEMPTED`，失败写 `DELIVERY_FAILED` 并保持 pending，成功才 confirm 并转 `DELIVERED`；每次尝试都写审计，`verify_chain` 覆盖投递链。`continue_on_error=True` 让同批其余消息继续投递。设计取舍：回执证明的是“sink 返回”，不是第三方真正送达；没有消息流水表，`in_reply_to` 只保字段。

### 26.2 计划级审批（O-2）

`PlanProposal` / `PlanStatus` + `plan_requests` 表（迁移 `0013_plans`）。计划事件 `PLAN_PROPOSED` / `PLAN_APPROVED` / `PLAN_REJECTED` 写入同一个 `task_events` 表的 `plan:<id>` 流，因此 `0014_event_stream_widen` 把流键放宽到 64 字符——事件存储仍只有一个，不为计划再开一张表。审批人与创建人必须不同且持 `approvals:decide`；批准后由控制面创建一个普通 Task（`client_request_id=plan-<id>`），计划转 `DISPATCHED` 并回填 task id 与状态；未处理计划由 sweeper 按 `PLAN_APPROVAL_TTL_SECONDS`（默认 900 秒）过期。不拆多任务 DAG，不新增“计划完成”事件：完成度从被派发任务的状态读取。

### 26.3 事件 payload 脱敏与截断（O-3）

`domain/redaction.py` 在 `EventStore.append` 构造 `TaskEvent` 之前清洗，写入方返回、状态机消费与重放读回的是同一份 payload，因此运行态与重放态不会分叉。规则覆盖私钥整段、`sk-*`、`gh[pousr]_*`、`xox[abprs]-*`、`AKIA/ASIA*`、`LTAI*`、`Bearer <token>`、`*_API_KEY/*_SECRET/*_TOKEN/password` 键值与 `postgres|mysql|mongo|redis` 连接串口令，命中替换为 `***REDACTED***`。单条上限 `EVENT_PAYLOAD_MAX_BYTES`（默认 262144，最小 1024）；超限时截断最长字符串叶子并写 `...[truncated: original N chars]`，字典键与列表长度保留。清洗确定性且幂等。取舍：审计表与 OTel span 属性未纳入；不做历史事件回填，因为 append-only 不允许原地改写。

### 26.4 工作区三流目录（O-4）

`FileTools(workspace_layout=True)` 启动时创建 `uploads/`（只读输入）、`deliver/`（交付物）、`tmp/`（草稿）、`repos/`（只读仓库）四区且不删除已有内容。读/搜限四区内，写/改只允许 `deliver` 与 `tmp`；越区返回 `read_only_zone` 或 `zone_required`，不再用笼统的 `out_of_root`。`search_files` 默认只搜 `uploads/`。生产 daemon 由 `FILE_TOOL_WORKSPACE_LAYOUT`（默认 true）启用。取舍：分区是工具层约束，不是操作系统级隔离；`repos/` 未接 git 初始化与 hooks。

### 26.5 验收与证据

`tests` 新增 O-1（2 unit + 1 PG）、O-2（3 unit + 1 API + 2 PG）、O-3（23 unit + 1 PG）、O-4（11 unit）用例；每条的证据分别在 `docs/evidence/O-001.md`～`O-004.md`，`verification-log.md` 有对应记录与 `AUDIT-001` 复核结论。

## 二十七、长期记忆接线（M-001，2026-12-03）

背景：记忆的存储、写入门槛、冲突更新与遗忘墓碑在 D6 已完成，但生产路径没有调用者——`PostgresMemoryStore` 只出现在测试里，`ContextBuilder.build(memory=...)` 是死参数，嵌入向量固定 8 维。本节把记忆变成运行时能力，同时保持三条不变量。

### 27.1 写入：控制面派生，不给模型记忆动词

模型不获得 `remember` 工具。唯一的写入来源是任务终态：`TASK_SUCCEEDED` 提交后，runner 用 `goal + final answer` 生成一条 `kind=episodic`、`confidence=0.6` 的记忆，`source_task_id` 与 `source_event_seq` 指向成功事件。写失败只记日志，不回头改写任务状态；同一 `(tenant, user, task, seq, kind)` 先查后写，重复执行返回既有记录。这样记忆是“事件的可重建投影”，而不是模型的一次副作用。

### 27.2 召回：每步一次，先预过滤再排序

每次模型调用前按 `goal` 生成查询向量，`PostgresMemoryStore` 先按 `tenant_id + user_id + embedding_model` 过滤，再按距离排序取前 `MEMORY_RECALL_LIMIT`（默认 3）。注入内容按 `MEMORY_CONTEXT_MAX_CHARS`（默认 2000）截断，截断发生在“进入事件”之前，因此事件与 prompt 永远是同一份字节。嵌入失败（超时、维度不符、无密钥）走 `MemoryUnavailable`：任务继续，事件记 `error=memory_unavailable`，不把记忆故障当成任务失败。

### 27.3 钉版：`MEMORY_RECALLED` 先于 `PROMPT_RENDERED`

新增 `MEMORY_RECALLED` 事件（决策见 [ADR 0006](adr/0006-memory-recall.md)），payload 含 `step_seq`、`query_sha256`、`embedding_model`、`embedding_dim`、`items[]`（id、内容 sha256、实际注入文本）与 `chars`。它只推进流位置，不进 `TaskState`，与 `PROMPT_RENDERED` 同类。`PROMPT_RENDERED` 的 payload 增加 `memory` 摘要（ids、count、chars、`sha256`）。重放时读取事件里的文本，不重新查库；否则同一前缀会因记忆库变化渲染出不同哈希，A2 的契约当场失效。内容在注入前过 `redact_text`，事件落账前还会经过 payload 脱敏，二者作用于同一字符串，不会出现“prompt 有密钥、事件被替换”的分叉。

### 27.4 嵌入：模型名与维度随行

`memory_records` 迁移 `0016_memory_embedding` 把 `vector(8)` 放宽为无维度 `vector`，新增 `embedding_model`、`embedding_dim`；旧行保留 `legacy-8`，新查询按模型名过滤，因此切换嵌入模型不会把两个向量空间混在一起。默认 `hash-v1` 是确定性词法嵌入（英文词 + 中文单字/二元组哈希到桶），只用于测试与本地演示，不声称语义质量；`EMBEDDING_PROVIDER=openai` 走兼容 `/embeddings`，要求真实密钥。API 只提供 `GET /v1/memories` 与 `DELETE /v1/memories/{id}`，写入仍归控制面。

### 27.5 验收与证据

- `tests/integration/test_memory_runtime.py`：召回事件先于渲染事件、`PROMPT_RENDERED.memory.ids` 与召回项一致、按事件重建的渲染哈希等于记录哈希、终态写入一条 episodic、跨租户召回为空、遗忘后列表消失。
- `tests/integration/test_memory_api.py`：未认证 401、列表只含本人、删除 204、重复删除 404。
- `tests/unit/test_embeddings.py`：确定性、归一化、共享词相似度高于无关文本。
- 既有 459 条用例全绿；新增 13 条后 `472 passed, 1 skipped`。证据 `docs/evidence/M-001.md`。

### 27.6 本阶段未做

不做模型主动 `remember` 工具（需要把身份传进 MCP handler，另开一项）；不做向量索引与嵌入成本核算；不做记忆抽取模型与冲突合并策略；不做跨租户共享记忆。检索质量只在词法层面验证，真实语义召回需 `openai` 模式与人工抽样。

基准是唯一例外：H2 的 `write_memory` 只把内容排入本 case 的提案队列，任务成功后才由 benchmark 调真实 `MemoryService` 提交，旧记录用 `supersedes` 标为被取代；失败任务丢弃提案。生产运行时仍不暴露该工具，决策见 [ADR 0008](adr/0008-benchmark-memory-proposal.md)。

## 二十八、Harness digest（O-6，2026-12-03）

`harness_version` 字符串无法证明两次跑批用了同一份代码。`harness/digest.py` 定义“版本 → 源码树哈希 → 能力声明”：`harness_digest()` 对 `harness/` 下所有 `*.py` 按相对路径排序后做 SHA-256；`HARNESS_CAPABILITIES` 固化 `h1-basic-v1`（无记忆/技能/外置/审批）与 `h2-enhanced-v1`（全开）。矩阵生成时校验声明特性必须在注册表中且一致——H2 再声明 `memory=true` 而执行器不读，会在生成计划时直接报错，而不是跑完才被发现。

`benchmark/runners/matrix.py` 的每条 run 与顶层 `harness` 块写入 digest；`execute.py` 的结果与报告、`live_agent.py` 的单用例与汇总也带 digest。运行时 `HARNESS_VERSION_MISMATCH` 的 fail-closed 行为不变；digest 只回答“可比性”，不替代版本注册。

验收：`tests/unit/test_harness_digest.py` 覆盖稳定性、源码变化、未知版本与特性漂移；`test_benchmark_matrix.py` 断言 96 条 run 的 digest 一致且计划块含能力声明。证据 `docs/evidence/O-006.md`。本阶段不做 digest 签名、不做跨机器构建复现，也不把 digest 写进任务事件。

## 二十九、基准矩阵统计（B-001 第一刀，2026-12-03）

矩阵此前只有计划：`live_agent` 按 case 覆盖结果，没有重复、cell、P50/P95、tokens/成本与失败分类。本轮先把统计口径做对，避免把“提示词差异”当成“Harness 收益”。

`benchmark/runners/aggregate.py` 以 `case × requested_model × harness_version` 为 cell，输出 `n`、`completed/incomplete/failed`、`scored`、`quota_blocked`、`mean_score`、nearest-rank `P50/P95` 墙钟延迟、`tokens`/`cost_usd`、`failure_kinds` 与 `run_ids`。`mean_score` 只统计有分数且未被额度墙阻塞的 run；没有 usage 的 provider 写 `null`，不写 0。报告 `runs[]` 保留每条 `run_id`、状态、得分、延迟、tokens、成本与 `raw_result_path`，报告本身写 `result_path`。

`execute.py` 与 `live_agent.py` 都支持 `--repeat`；`live_agent` 还累计每次模型调用的 usage/`cost_micros`，并给每条结果写 `quota_blocked`、`failure_kind`、`latency_ms`。`--merge` 以 `(case_id, repeat_index)` 为键，重复跑不再互相覆盖。`execute.py` 额外写 `benchmark/reports/matrix-report.json`。

验收：`test_benchmark_aggregate.py`（5）、`test_benchmark_live.py`（1）、`test_benchmark_runner.py` 增 1；确定性 FakeModel `--repeat 3` 跑出 96 runs / 32 cells，全部 cell n=3、均分 1.0；全量 `479 passed, 1 skipped`。证据 `docs/evidence/B-001.md`。边界：FakeModel 全绿不是模型质量；H2 真实化（第二刀）与单一路径（第三刀）未启动；真实模型未重跑。

## 三十、H2 真实化（B-001 第二刀，2026-12-03）

第二刀解决的是“H1/H2 只有提示词差异”：`live_agent.py` 从 `features` 读开关，H1/H2 的工具集、上下文、记忆、技能、Artifact 与审批路径都不同。

### 30.1 工具集由 features 裁剪

`visible_tools(case, features)` 不再原样使用 `case.tools`。记忆与技能在 H2 是 harness 能力，因此 `recall_memory`、`search_skills`、`load_skill`、`request_approval` 不再作为模型动词暴露；`write_memory` 只在 H2 的冲突用例保留为合成工具。H1 关闭记忆时，`recall_memory`/`write_memory` 一并消失。这样 H1 不能靠“模型自己调记忆工具”追上 H2，评分也不再数这些工具调用。

### 30.2 真实 ContextBuilder 与运行时能力

每次模型调用前：H2 用 `MemoryService.recall(goal)` 召回，提交 `MEMORY_RECALLED`（含实际注入文本、id、sha256、模型/维度），再把记忆文本传给 `ContextBuilder.build(...)`；技能由 `SkillSelector.select(goal, manifests)` 选一次，提交 `SKILL_SELECTED`，技能正文由 `ContextBuilder` 注入；所以 `PROMPT_RENDERED` 同时带 `prompt_sha256`、`tool_count`、`memory` 摘要与 `skills` 列表。H1 不产生这些事件，`tool_count` 也因工具裁剪而更少。

`read_large_dataset` 的 handler 按 `artifact_offload` 开关分叉：H2 返回 preview + `mem://`，H1 返回全文、不产生 URI。`sensitive_write` 的 descriptor 在 H2 标为 high，`ToolAccessController.assess` 返回 `APPROVE` 后提交 `APPROVAL_REQUESTED`，脚本化审批人提交 `APPROVAL_DECIDED(approved=true)`，状态回到 `RUNNING` 后执行；H1 的同一工具标为 low，直接执行、没有审批事件。

### 30.3 评分改为看事件

`preference-recall` 看 `MEMORY_RECALLED`（有 items）与最终答案是否含结论；`skill-selection` 看 `SKILL_SELECTED` 是否含 `report-writer`；`approval-resume` 看 `APPROVAL_REQUESTED` 与 `sensitive_write` 是否执行；`large-tool-result` 的引用检查接受 `artifact:<16+ hex>` 或 `mem://`，不再被 `artifact:none` 蒙混。所有 event 都从已提交的流里重新读取，不从 worker 内存推断。

### 30.4 验收与边界

- `test_benchmark_live.py` 新增 4 条 H1/H2 差异用例；`test_live_agent.py` 的未暴露工具用例按新评分改为 0.5。全量 `483 passed, 1 skipped`。
- 脚本化对照：preference/skill/approval/large 四例 H1 分别为 0.5/0.5/0.5/0.667，H2 均为 1.0；conflicting H1 0、H2 1.0。
- 边界：`write_memory` 仍未接真实写入；审批人是脚本化的；第二刀时 `live_agent` 仍是平行循环，第三刀已收口。真实模型未重跑，以上分数不构成能力结论。

## 三十一、基准与运行时共用 TaskRunner（B-001 第三刀，2026-12-03）

第三刀解决的是“基准自己维护第二套循环”：`live_agent` 虽然有真实 `ContextBuilder`、记忆、技能与审批组件，但事件提交顺序、租约和续跑仍是 benchmark 自己的 `for` 循环。这样报告只能证明基准循环正确，不能证明生产 `TaskRunner` 正确。

### 31.1 两个注入端口

`TaskRunner.__init__` 新增 `event_store: EventStore | None` 与 `attempt_queue: AttemptStore | None`。二者同时提供时：

- `_load` 直接从注入的 `EventStore.stream_after(task_id, 0)` 读事件，不创建 PostgreSQL session；
- `_commit` 用 `FencedEventStore(event_store, attempt_queue).append(...)` 提交，仍校验 attempt 的 fencing token；不调用 `PostgresTaskProjector`；
- `meter_events` 追加到 `self._metered_events`，不写 `meter_events` 表；基准传 `metering=None`，不影响评分。

未注入时走原来的 PostgreSQL 路径：`PostgresEventStore` + `PostgresAttemptQueue` + projector + 计量表，既有 `test_harness_runner.py` / `test_skill_selection_runner.py` 的行为不变。

### 31.2 基准不再有平行循环

`live_agent.run_case` 现在：

1. 创建 `InMemoryEventStore` / `InMemoryAttemptQueue`，构造 `TaskRunner(None, provider, ..., event_store=events, attempt_queue=queue)`；
2. 提交 `TASK_CREATED`（含 tenant/user/scopes/trace/budget），`queue.enqueue` 后 `claim` 一个 attempt；
3. 调 `runner.handle(attempt)`；若 reducer 重建出 `WAITING_APPROVAL`，完成当前 attempt，由 `_BenchmarkApprovalResumer` 追加 `APPROVAL_DECIDED` 并 enqueue，再 claim 新 attempt；
4. 从已提交事件流派生 final、tokens/cost、工具、记忆、技能、审批信号与 artifact URI，按原口径评分。

`ApprovalService.resume` 接 `_BenchmarkApprovalResumer.resume` 绑定方法；生产环境仍用 `PostgresApprovalResumer`。未知工具路径改为先提交 `TOOL_RESULT_COMMITTED`（带错误）再以 `TOOL_NOT_AVAILABLE` 失败，确保“模型发起过”在事件流里留痕。

### 31.3 验收

- `test_benchmark_live.py` / `test_live_agent.py` 共 10 条全绿；其中审批用例验证 `WAITING_APPROVAL → APPROVAL_DECIDED → 新 attempt`，artifact 用例验证 URI 从事件 payload 提取，未知工具用例验证“留痕但失败”。
- 全量 `483 passed, 1 skipped`。
- `make benchmark` 仍为 96 runs / 32 cells / completed 96 / mean_score=1.0；H1/H2 脚本化对照保持差异（preference 0.5/1.0、skill 0.5/1.0、approval 0.5/1.0、large 0.333/1.0、conflicting 0/1.0）。
- 决策与边界见 [ADR 0007](adr/0007-single-execution-path.md)。

### 31.4 本刀不做

不做基准专用 PostgreSQL schema 与真实数据库跑批；不做计量端口，注入模式下 `meter_events` 不落库；不做真实审批服务与外部通知；`execute.py` 的确定性校准路径仍走 `AgentLoop` + `FakeModel`，不混称为运行时证据。

## 三十二、成本与上下文三指标（O-7，2026-12-03）

矩阵已能回答“哪个配置分数高”，但不能回答“同分为什么更贵”。本节只加报告层归因，不改事件 schema：缓存命中、上下文占用和单条探活。

### 32.1 缓存命中

`normalize_usage` 只在提供商确实返回 `prompt_tokens_details.cached_tokens`（或 `input_tokens_details.cached_tokens`）时写入 `cached_input_tokens`；字段缺失就保持缺失，不用 0 冒充“未命中”。`live_agent` 只在该 run 所有产生 usage 的模型调用都报告缓存时计算：

\[
cache\_hit\_rate = \frac{\sum cached\_input\_tokens}{\sum input\_tokens}
\]

任一调用缺字段则整个 run 为 `null`。cell 聚合只对报告了缓存的 run 按 input 加权，不做“缺失当 0”的平均。

### 32.2 上下文占用

每条 run 取所有 `PROMPT_RENDERED.prompt_chars` 的最大值，除以声明的窗口字符数：

\[
context\_occupancy = \frac{\max(prompt\_chars)}{context\_window\_chars}
\]

窗口由 `BENCH_CONTEXT_WINDOW_TOKENS` 声明，默认 `128000`，按 4 chars/token 折算为 `512000` chars。run 同时记录 `context_window_tokens`、`context_window_chars`、`prompt_chars` 与 `context_occupancy`，读者可以复核分母。这是粗估，不是提供商的 tokenizer。

### 32.3 单条探活

报告顶层 `probe` 取第一条 run 的状态、延迟、tokens、成本、cache 与 context；没有 run 时为 `null`。`scripts/check_provider.py` 另输出一条不带运行时的事件探活：提供商原始 usage、`cached_input_tokens` 与 `cache_hit_rate`，用于跑矩阵前确认 relay 是否返回缓存字段。

### 32.4 验收

- `test_usage.py`：缓存字段存在时保留、缺失时不写 0。
- `test_benchmark_aggregate.py`：cell 缓存率按 input 加权、上下文取最大、`probe` 指向首条 run；无数据时为 `null`。
- `test_benchmark_live.py`：脚本化 provider 返回 `cached_tokens=40/input=100`，run 记录 `0.4` 与上下文占比。
- `test_benchmark_matrix.py`：计划顶层 `metrics` 声明三字段。
- 全量 `488 passed, 1 skipped`。

### 32.5 本阶段不做

不新增数据库列，不把指标写入任务事件；不改 provider 协议；不做真实 tokenizer 计数；FakeModel 校准路径没有 prompt/usage，报告三项为 `null`，真实模型跑批才填充。

## 三十三、K2-3 审批升级与通知 sink

### 33.1 升级不是新审批

审批对象仍是同一条 `approvals` 记录：`escalated_to` 记录第二审批人，`escalated_at` 记录升级时间。新增 `APPROVAL_ESCALATED` 任务事件，但 reducer 只把它当记账事件，任务仍停在 `WAITING_APPROVAL`。这样批准/拒绝仍只改一条审批，不会出现两条互相竞争的审批。

### 33.2 TTL 过半选人

`ApprovalSweeper` 取 `PENDING` 且未升级过的审批，在 `requested_at + (expires_at-requested_at)/2` 之后从同租户 `authz_grants` 选人：

\[
candidate = \min \{ subject \mid grant.subject \ne applicant,\ approval:decide \in actions(role) \}
\]

没有候选时仍写 `escalated_at`，`escalated_to` 为空，并审计拒绝原因，避免每轮重复升级。未注入 `role_grants` 的 sweeper 不做升级，保持旧行为。

### 33.3 通知复用 outbox

`ApprovalService` 在请求与决定后分别写 `approval.requested`、`approval.decided`。daemon 的 outbox handler 是 `WebhookNotifier`：HTTP 2xx 才确认，非 2xx 抛错，dispatcher 保留消息并写失败回执。未配置 URL 时抛 `NotificationSinkUnavailable`，消息保持 pending，`message_delivery.last_error="notification webhook is not configured"`，不把“没有 sink”伪装成“已通知”。

### 33.4 到期终态

审批到期仍走既有路径：审批 `EXPIRED`，任务追加 `APPROVAL_EXPIRED`，reducer 置 `FAILED`，`failure.code=APPROVAL_EXPIRED`。没有引入 `WAITING_APPROVAL_EXPIRED` 第六个任务状态；独立状态会波及 runner、reaper、队列深度、API 终态与状态机五处集合，当前用终态失败码表达同一语义。

### 33.5 事务边界

审批落库与 outbox 入队仍是两个事务，审批存储没有共享 session 的 Unit of Work。正常路径可追责，但决定已提交而 outbox 入队失败时通知会丢；同事务化留到审批存储重构。webhook 只验证 2xx，不代表第三方已读；无签名、退避与死信。

### 33.6 验收

- `test_approval_escalation.py`：过半升级到 `tenant-a/approver-b`、任务仍 `WAITING_APPROVAL`、最后事件 `APPROVAL_ESCALATED`、outbox 有 `approval.escalated`、审计 decision=allow；再次 sweep 不重复；无候选时审计 deny。
- `test_approval_notifications.py`：请求/决定各写一条 outbox，payload 带 expires_at/decided_by；无 outbox 仍可用。
- `test_notifications.py`：webhook 2xx 成功、503 失败、非审批主题不投递、未配置 URL 时消息 pending 且回执失败。
- 全量 `497 passed, 1 skipped`。


## 三十四、S-001 审计与 OTel span 脱敏

### 34.1 写入前清洗

审计链与 trace 都是“写入即永久”：审计链不能回填改写，span 一旦导出也无法撤回。因此清洗点放在 `AuditStore.append` 与 `set_redacted_attribute`，不在查询/展示路径。

### 34.2 审计 reason

`domain/audit.py` 的 `sanitize_audit_entry` 只改 `reason`：干净对象返回同一引用，脏对象用 `replace` 生成新对象。两个存储实现都在算哈希前调用它，所以 `entry_hash` 覆盖的是清洗后的内容，`verify_chain` 仍能证明“存储的就是写入的”。`actor_subject`、`resource_id`、`action` 等标识字段不清洗，避免审计定位信息被误抹。

### 34.3 Span 属性

`domain/redaction.py` 提供 `redact_attribute` 与 `set_redacted_attribute`：字符串走同一套 `redact_text`，字符串序列复制后逐项清洗，数字/布尔原样。`telemetry.py`、`dispatcher.py`、`runner.py` 的所有 span 属性都改走该入口；`src/aegisloop` 内不再有裸 `set_attribute`。

### 34.4 验收

- `test_audit_redaction.py`：干净 reason 同一对象；三类凭据写链前替换；哈希与清洗后内容一致；链验证通过。
- `test_audit_redaction_pg.py`：真实 PostgreSQL 行内 reason 无原文。
- `test_span_redaction.py`：step action 与 tool name 注入 provider key 后，导出 span 只有 `***REDACTED***`。
- `test_telemetry.py`：原有父子关系与指标不受影响。
- 全量 `502 passed, 1 skipped`。

### 34.5 边界

只清洗审计 `reason`；span 只处理字符串与字符串序列；metrics attribute 未统一清洗；不做历史回填；正则仍是识别式而非熵检测。


## 三十五、A-003 准入 429 与主动压测

### 35.1 响应契约

准入闸满时仍返回 429，但不再只有一句 `detail`：响应头带 `Retry-After`，正文带 `code=QUEUE_SATURATED`、当前 `limit` 与 `used`、以及同一个 `retry_after_seconds`。重试秒数来自 `Settings.admission_retry_after_seconds`，默认 5，校验为至少 1：

\[\text{Retry-After} = \max(1,\ \text{admission\_retry\_after\_seconds})\]

`QuotaExceeded` 是配额耗尽的 429，语义不是“稍后重试”，本轮不强行给它加同一个头。

### 35.2 主动压测口径

`scripts/load_admission.py` 在隔离 PostgreSQL 上启动真实 app，但不启 worker：任务创建后保持 `PENDING`，全局非终态闸被前 `limit` 条填满，后续请求必然 429。压测只回答两件事：

\[\text{rejection rate} = \frac{\text{429}}{\text{total requests}}, \qquad \text{recovery} = t_{\text{next 201}} - t_{\text{first cancel}}\]

脚本先断言准入数恰好等于 `limit`、所有 429 的 `Retry-After` 与结构化 `code` 一致；再取消已准入任务，轮询到下一次 201，记录恢复耗时。连接池上限是 15，因此默认并发限制为 8，避免把“连接池排队”误记成准入拒绝。

### 35.3 验收

- `test_backpressure_api.py`：第二条创建返回 429，`Retry-After=5`，body 的 `code/limit/retry_after_seconds` 正确。
- `test_admission_backpressure.py`：默认 5 秒；环境变量可覆盖为 2；0 被校验拒绝。
- 隔离库 80 请求 / 并发 8 / 闸 4：4 准入、76 拒绝、拒绝率 95%、取消后 0.057 秒恢复。
- 全量 `503 passed, 1 skipped`。

### 35.4 边界

压测走进程内 ASGITransport，不含真实网络与多进程；跨进程全局闸、按租户公平准入与告警仍未做。429 只覆盖 `QUEUE_SATURATED`，配额耗尽的 429 尚未统一带头。


## 三十六、U-001 事件唤醒 SSE 与控制台真实数据

### 36.1 推送从轮询改为提交后唤醒

任务事件仍只追加一次，SSE 端不改变游标语义。新增 `MemoryEventListener` 与 `PostgresEventListener`：

- 内存后端在 `append` 成功提交后 `publish(task_id)`，同一进程内的 watcher 立即被唤醒；
- PostgreSQL 在迁移 `0018` 中给 `task_events` 建 `AFTER INSERT` 触发器，执行 `pg_notify('aegisloop_events', NEW.task_id)`；
- 每个 SSE watcher 调用 `subscribe(task_id)` 拿到独立订阅；事件提交后唤醒所有订阅，不再共享一个会被先醒者 `clear` 的 `Event`；
- `_event_stream` 持有可选 listener：有通知就醒来读新事件，无 listener 时保留 0.5 秒轮询作为单测回退；
- 15 秒无事件发一次 keep-alive，客户端断开由请求生命周期收尾。

订阅在首次读事件之前建立，通知落在“读之后、等待之前”也能被捕获。`PostgresEventListener` 由 supervisor 每 0.5 秒检查 LISTEN 连接，断线后指数退避重连（上限 8 秒）并唤醒所有流重读游标；断线窗口内的 NOTIFY 会丢，但事件本身仍在 `task_events`，重读可恢复。迁移已应用到 `aegisloop` 与隔离库 `aegisloop_a003`。

### 36.2 计划列表

`POST /v1/plans` 之外新增 `GET /v1/plans`：

\[\text{limit} \in [1, 200], \qquad \text{default}=50\]

`PlanService.list_plans` 先按租户过滤；持有 `approvals:decide` 的主体看全租户，其他角色只看 `user_id` 等于自己的计划。返回值复用 `PlanResponse`，不新增状态字段。

### 36.3 基准报告只读真实文件

`BenchmarkReportStore` 只扫描配置目录下直接 `*.json` 子文件，不递归：

- 校验 JSON 可解析且 `runs_total` 存在；
- 摘要按 `generated_at` 倒序；
- 详情只接受列表中出现过的 stem，拒绝 `../` 路径；
- 缺失返回 404，坏文件跳过而不是伪造空报告。

`GET /v1/benchmark-runs` 列摘要，`GET /v1/benchmark-runs/{run_id}` 返回完整报告；`POST` 仍返回 501，因为异步矩阵任务还没有接进运行时。

### 36.4 控制台

`web/console.html` 新增“计划”“成本与用量”导航页，并在探测到 API 后拉：

- `/v1/plans` 渲染真实计划行（状态、步数、token、调用数）；
- `/v1/usage` 渲染真实 ledger（token、工具、存储、墙钟、成本）；
- `/v1/benchmark-runs` 取最新报告详情，用报告 `cells` 动态构建 heatmap 与 cell 详情。

离线或 API 不可达时显示 `SNAPSHOT`，不把静态样例伪装成实时数据。任务详情页用 `fetch + ReadableStream` 解析 SSE，带 Bearer 头、`AbortController`、断线 1 秒重连、120ms 节流渲染；事件到达后按 `TASK_*` 映射任务状态。直接打开任务 URL 时，路由 id 会补进 hydrate 列表，不再只依赖 `localStorage`。

### 36.5 验收

- `test_sse_stream.py`：内存事件 `append` 后 `wait` 立即返回；无事件超时。
- `test_event_notify_pg.py`：真实 PostgreSQL 插入事件后 `LISTEN` 收到 `task_id`。
- `test_plan_approval.py`：审批人看全租户，普通用户只看本人。
- `test_benchmark_reports.py`：列表排序、坏 JSON 跳过、路径穿越与未知 id 拒绝。
- `test_console_data_api.py`：`/v1/plans`、`/v1/usage`、`/v1/benchmark-runs` 列表与详情。
- 真实联调：任务 `4b14c780-f194-4e5e-ad9c-42ec7fdd36f2` 在 0.5 秒内收到 4 个 SSE 帧（`TASK_CREATED`、两条 `AUTHZ_DECISION`、`TASK_CANCELED`）；计划页、用量页、基准页截图均来自 PostgreSQL 真实数据。
- `test_sse_stream.py`：两个 watcher 各自收到同一通知，不再互相清除。
- `test_event_notify_pg.py`：真实连接关闭后 supervisor 自动重连。
- 全量 `517 passed, 1 skipped`。

### 36.6 边界

- 断线窗口内的 NOTIFY 会丢；supervisor 重连后唤醒重读，不保证通知零丢失，只保证已提交事件最终可见。
- 重连检测是 0.5 秒轮询，退避上限 8 秒；连接长期不可用时最坏等一次 15 秒 keep-alive。
- 每个订阅在断开时移除；异常路径若生成器未正常收尾，订阅会留到进程结束，当前由请求生命周期兜底。
- 基准页只展示最新一份报告；`BENCHMARK_REPORT_DIR` 相对进程 cwd，换目录启动会读不到。
- 计划页只读，不提供审批操作；本地 token 无 `approvals:decide`，只看到本人计划。

## 三十七、O-5 技能三态路由

### 37.1 三通道

`SkillManifest` 新增：

- `kind`：`skill | command | expert | connector`，先落四类资产元数据；
- `routing`：`pinned | keyword | always_on`，默认 `keyword`，保持旧 roster 的 BM25 行为。

选择顺序固定为：

\[
\text{pinned mention} \succ \text{always\_on} \succ \text{keyword BM25}
\]

- **点名**：查询里 `#id` 精确命中 roster，直接入选，`channel=pinned`、`ranker=exact`；`#id` 不在 roster 抛 `SkillNotFound`，runner 记 `TASK_FAILED`，`failure.code=SKILL_NOT_FOUND`，不调模型。
- **关键词**：只有 `routing=keyword` 的 manifest 进入 BM25；`pinned` 不参与关键词匹配，`always_on` 不重复计分。
- **常驻**：所有 `routing=always_on` 的 manifest 按 id 排序注入，受 `SKILL_ALWAYS_ON_TOKEN_BUDGET` 约束。

### 37.2 常驻 token 上限

正文仍由 `SkillLoader` 按 checksum 注入，不改变钉版。roster 加载时按正文估算 token：

\[\text{tokens} = \max\left(1, \left\lfloor \frac{\text{chars}}{4} \right\rfloor\right)\]

选择器累加 `always_on` 的成本，超过预算的后续技能不再入选；每个入选技能把 `context_tokens` 写进 `skill_selected` 事件，供上下文占用核对。没有正文的 roster 用描述长度作为成本下限，避免预算形同虚设。

### 37.3 事件与兼容

`skill_selected` 事件新增 `channel`、`kind`、`context_tokens`，原有 `skill_id/version/score/reason/ranker/checksum` 不变。BM25 仍是默认路径；checksum 校验、正文按需注入与外部 reranker 的候选集语义不变——reranker 只重排 `keyword` 候选，不碰 `pinned` 与 `always_on`。

### 37.4 验收

- `test_skill_routing.py`：点名选中不相关键词的 pinned 技能；只有 keyword 进 BM25；`always_on` 按预算截断；未知 `#id` 抛 `SkillNotFound`；`shortlist` 仍只返回元数据。
- `test_skill_roster.py`：`routing/kind` 保留，正文 token 成本入 catalog。
- 全量 `517 passed, 1 skipped`。

### 37.5 边界

- 四类资产只到 `kind` 元数据；斜杠命令解析、hooks 挂载点与连接器生命周期未做。
- `always_on` 成本是 `chars/4` 估算，不是真实 tokenizer；预算按 manifest 顺序截断，不做优先级排序。
- 点名语法只认 `#id`，不支持 `#id@version` 或自然语言别名；未知点名会让整个任务失败，而不是降级为 BM25。
