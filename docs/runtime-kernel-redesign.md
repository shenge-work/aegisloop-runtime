# 从五大职责到可托管内核

> 文档定位：对 
>
> [technical-plan.md](technical-plan.md)
>
>  的设计校准提案（revision 27 候选）。不改变现有执行语义，只补一层 "内核" 和几处 "接线"。合并进路线图前，本文与执行手册、验证记录需同步。

## 0. 结论

截图里的五条职责是**能力面**，不是 runtime 的完整定义。真实可托管的 runtime 是：

**五条纵向能力 + 三条横向切面。**



* 纵向：Memory/State、Tool Registry、Scheduler、Permission、Observability —— 各自提供一种能力。

* 横向：**Tenancy（谁在用）、Metering（用了多少）、Audit（做过什么）** —— 必须由同一个内核统一提供。

横向三条一旦下放给各模块自己实现，五条能力就会各自长成孤岛：记忆层自己判归属、工具层自己记账、调度层自己算配额，最后没人能回答 "这个租户这一小时花了多少钱、谁批准了那次写操作"。

按这个口径对 AegisLoop 现状做判定：



| 维度                         | 判定             | 一句话                          |
| -------------------------- | -------------- | ---------------------------- |
| Memory / State             | 存储层达标，装配层缺失    | 事件与快照很扎实，但记忆没接进执行循环          |
| Tool Registry              | 注册表达标，运行时治理缺失  | 能注册能校验，但工具还没真正被 agent 调用     |
| Scheduler                  | 恢复达标，调度缺一半     | 能接管能续跑，但没有触发器、优先级和公平性        |
| Permission                 | 门禁达标，策略与可证明性缺失 | 有 scope 和四眼，但没有可配置策略、没有防篡改审计 |
| Observability              | 只有开关，没有事实      | OTel 初始化了，但没有一处 span、没有计量    |
| Tenancy / Metering / Audit | 全缺             | tenant\_id 只是个字符串，账本与审计链不存在  |

最关键的三个缺口不是 "少功能"，而是**没咬合**：



1. 执行循环还不是 agent loop —— 没有 planner、没有上下文装配、没有工具结果回填。

2. 治理散落在各模块 —— 每个模块各自校验身份，内核不统一提供租户、配额、账本。

3. 观测没有事实 —— 事件流是事实，但 trace、成本、指标三者没有接到同一根时间轴上。

## 1. 判定口径

不要用 "有没有这个模块" 来判断，用三条标准：



1. **接入执行链路**：它是否在 `AgentLoop` 或 Worker 的真实路径上被调用，而不只是有单测。

2. **有不变量测试**：它的核心承诺是否有一条可执行的断言（不是文档描述）。

3. **可外部验证**：第三方能否用 API 或数据证明它成立（不是 "我们自己说做了"）。

按这个口径，"有模块" 和 "有职责" 是两件事。下面逐条对照。

## 2. 五条职责逐条对照

### 2.1 Memory / State

**已有（有测试、有证据）**



* `task_events` 为唯一事实源，`(task_id, event_seq)` 唯一；Checkpoint 只加速恢复（`infrastructure/persistence/checkpoints.py`）。

* Task / Attempt / Step 三层状态分离，Reducer 重放一致性已验证（`domain/reducer.py`、`domain/state_machine.py`）。

* 大结果外置 Artifact，事件只存引用与摘要（`execution/loop.py::_materialize`）。

* pgvector 记忆召回、冲突更新、遗忘墓碑、tenant/user 归属校验（`memory/store.py`）。

**缺**



| 缺口                | 证据                                                                                 | 影响                      |
| ----------------- | ---------------------------------------------------------------------------------- | ----------------------- |
| 记忆没接进循环           | `AgentLoop.step()` 的 request 只有 `task_id/goal/harness_version/step/last_event_seq` | 记忆是整个系统里唯一 "存了但没人读" 的模块 |
| 没有 ContextBuilder | 全仓 grep 无 `ContextBuilder` / `compact`                                             | 上下文窗口、预算感知截断、工具结果摘要都无实现 |
| 记忆写入没有策略          | `memory/store.py` 只有存储契约                                                           | 何时写、写什么、冲突怎么合并，全留给调用方   |
| Checkpoint 触发条件太窄 | `loop.py` 只在 `model_calls % n == 0` 时保存                                            | 工具步、审批步多的时候恢复成本高        |

判定：**存储层是项目最强的一块，装配层是空的。** "让状态独立于某次 prompt" 在存储上成立，在推理上不成立 —— 因为推理时根本没读状态。

### 2.2 Tool Registry

**已有**



* 注册即钉住 checksum，工具列表事后变更会被拒绝（`mcp/registry.py::McpRegistry.resolve`）。

* JSON Schema 参数校验、`tools/list` 与 `tools/call` 语义（`LocalMcpServer`）。

* 可见性与授权分离：planner 只看到有 scope 的工具，调用时再校验一次（`security/tool_access.py`）。

* Skill manifest + 渐进式披露（`skills/manifest.py`、`skills/loader.py`）。

* 幂等键 + 请求哈希 + UNKNOWN 对账（`tools/gateway.py`、`application/tool_executor.py`）。

**缺**



| 缺口                | 现状                                       | 影响                                  |
| ----------------- | ---------------------------------------- | ----------------------------------- |
| 只有进程内 MCP         | `LocalMcpServer` 明确 "不实现完整线协议"           | 无法接真实第三方 MCP Server，无法做超时 / 重连 / 取消 |
| 工具没被 planner 看见   | `AgentLoop` 不注入工具 schema，也不解析 tool\_call | 注册表再完整，agent 也用不上                   |
| 版本只有 "能取到"，没有生命周期 | `versions()` 存在，但无 deprecation / 兼容窗口    | 工具升级会静默改变 agent 行为                  |
| 无凭据注入             | 工具 handler 只拿 arguments                  | 无法做 per-tenant secret、OAuth 代持      |
| 无出口治理             | 无 egress 白名单、无沙箱开关                       | 工具能访问任意网络，等于权限模型有个洞                 |
| 无 tool 级限流 / 并发隔离 | 无 rate limit                             | 一个坏工具可以打穿整个 worker                  |

判定：**注册表契约达标，运行时治理只做了前一半。** 真正的 Tool Registry 不只是 "能注册"，还要能回答 "这个工具对谁可见、用谁的凭据、能出哪些网、失败怎么退避"。

### 2.3 Scheduler

**已有**



* PostgreSQL `FOR UPDATE SKIP LOCKED` 领取，lease + heartbeat + fencing token（`execution/worker.py`、`execution/lease.py`、`execution/fenced.py`）。

* Reaper 回收过期租约，僵尸 Worker 提交被拒。

* Attempt 重试与 Task 历史分离；外部 SIGKILL 恢复已验证。

**缺**



| 缺口        | 现状                              | 影响                                |
| --------- | ------------------------------- | --------------------------------- |
| 只有 API 触发 | 任务只能 `POST /v1/tasks` 进来        | 没有 cron、没有事件触发、没有 webhook，长任务无法自驱 |
| 无优先级      | `task_attempts` 无 `priority` 列  | 交互式任务和批处理抢同一队列                    |
| 无延迟调度     | 无 `run_at` / `scheduled_at`     | "10 分钟后执行" 只能靠外部 sleep            |
| 无租户公平性    | claim 是全局的                      | 一个租户灌 1000 个任务，其他租户饿死             |
| 无准入与背压    | 创建任务不看队列深度                      | 雪崩时没有拒绝入口                         |
| 取消不传播     | `loop.py` 只在 step 前检查 CANCELING | 正在跑的模型 / 工具调用不会被打断                |

判定：**"恢复" 这一半做得比多数开源项目好，"调度" 这一半基本没做。** 截图把 "长任务、队列、触发器与恢复" 放在一条里，实际上恢复和触发器是两套机制。

### 2.4 Permission

**已有**



* 默认拒绝；scope + tenant/user ownership 双校验（`security/policy.py`）。

* 四眼审批：决策需要独立 scope、独立的人、一次性消费、TTL（`application/approvals.py`）。

* 只追加审计，拒绝与放行同权重（`domain/audit.py`）。

* JWT 校验 issuer/audience/tenant 映射，tenant 来自服务端映射而非客户端声明（`security/jwt.py`）。

* Artifact 归属校验。

**缺**



| 缺口          | 现状                                                 | 影响                           |
| ----------- | -------------------------------------------------- | ---------------------------- |
| 策略引擎是硬编码单实现 | `DefaultPolicyEngine` 只看 `required_scope` + `owns` | 无法表达 "财务租户禁止写操作" 这类规则；无策略版本化 |
| 单密钥 HS256   | 无 OIDC / RS256 / 轮转                                | 生产身份接入要重写                    |
| 无风险分级       | 所有工具同一粒度                                           | 读文件和转账走同一审批门                 |
| 审批无升级       | TTL 到了只能过期                                         | 没人审就卡死，不会升级给第二人              |
| 审计不可验证      | 无 `prev_hash` / `entry_hash`                       | "我们记了审计" 无法被第三方证明没被改         |
| 无 secret 托管 | 无 vault 抽象                                         | 凭据只能进环境变量，租户间无法隔离            |

判定：**门禁形状是对的，缺的是可配置与可证明。** 这两点恰好是企业采购时最先问的。

### 2.5 Observability

**已有**



* OTel provider 初始化与可选 OTLP 导出（`observability/tracing.py`）。

* 任务事件流可增量读取，作为最细粒度的事实记录。

* Benchmark runner + 原始结果 + 溯源报告。

**缺**



| 缺口            | 现状                                | 影响                                 |
| ------------- | --------------------------------- | ---------------------------------- |
| 没有 span       | 全仓无 `start_span` 调用               | trace 后端接上了，但没有数据                  |
| 没有计量          | `cost_micros` 只是原样记录 provider 返回值 | 没有单价表，算不出钱；没有按租户聚合                 |
| 没有 metrics    | 无 Prometheus / 计数器                | 队列深度、P95 延迟、失败率、成本都看不到             |
| trace\_id 不贯穿 | 只有 approval 带 trace\_id           | task → step → tool → model 无法串成一条链 |
| 评测与运行时无关联键    | benchmark 结果只有 model/harness      | 无法回答 "这次改动让哪个用例退化了"                |
| 无 SLO / 告警    | 无                                 | 出了问题只能等用户报                         |

判定：**这是五条里最弱的一条。** 现在的 "可观测" 等于 "有日志可查"，离 "能定位、能归因、能回归" 还差三层。

### 2.6 横向三条（截图没写，但真实 runtime 必须有）



| 切面       | 现状                                     | 缺什么                                         |
| -------- | -------------------------------------- | ------------------------------------------- |
| Tenancy  | `tenant_id` 是字符串，来自 JWT 映射或本地配置        | 无 `tenants` 表、无生命周期、无套餐 / 配额、无隔离级别声明、无按租户密钥 |
| Metering | 只有 step 级 token 上限（`domain/budget.py`） | 无 usage ledger、无单价版本、无月结口径、无成本归因            |
| Audit    | append-only，有拒绝记录                      | 无哈希链、无查询 API、无保留 / 导出策略、无 "谁改过策略"           |

这三条是 "可托管" 的全部含义。没有它们，runtime 只是一个跑得起来的技术 demo；有了它们，才能对客户承诺隔离、计量和追责。

## 3. 三个真实缺口

### 缺口 A：执行循环还不是 agent loop（最致命）

`AgentLoop.step()` 做的是：读状态 → 检查预算 → 拼一个 5 字段 request → 调模型 → 落事件。它没有：



* 工具 schema 注入（模型不知道有哪些工具）

* tool\_call 解析与分发（模型说了也不算）

* 工具结果回填与观察（下一轮看不到工具返回）

* 上下文装配（历史、记忆、artifact 引用怎么进 prompt）

* 多步终止条件（除预算外没有 "任务完成" 判定）

结果就是：`mcp`、`skills`、`memory`、`tool_executor` 各自都有测试，但没有一个在真实执行路径上。README 里 live benchmark "单轮对话、不注入 Tool Gateway" 的说明，本质上是在承认这一点。

这不是 "再补个模块" 的问题，而是**执行器的骨架要重画**：从 "模型调用循环" 变成 "规划 — 行动 — 观察循环"。

### 缺口 B：治理散落

`IdentityContext` 被每个模块各自接收、各自校验：`TaskService` 校验所有权、`ToolAccessController` 校验 scope、`MemoryStore` 校验归属、`ApprovalService` 校验 owns。每处都对，但合起来没有统一口径：



* 谁来决定这个租户本月还能不能创建任务？没有。

* 谁来记录这次工具调用花了多少钱？没有。

* 谁来保证所有拒绝都进了同一个可验证的链？没有。

治理必须上提成内核，否则每加一个模块就要重新实现一遍。

### 缺口 C：观测没有事实

事件是事实，trace 是空壳，计量是透传。三者没有共享主键，所以无法回答 "这条慢 trace 对应哪个事件、花了多少钱、属于哪个租户"。

## 4. 设计调整：引入 L0 Kernel

### 4.1 分层



```
L0 Kernel（新增，所有模块只消费不实现）
  ├─ KernelContext      唯一身份 + 关联 ID + 策略版本
  ├─ Tenant / Quota     租户生命周期、套餐、准入配额
  ├─ Meter              消耗计量（模型/工具/存储/墙钟）
  ├─ AuditChain         哈希链审计 + 验证 API
  └─ PolicyBundle       版本化策略包

L1 五条能力（现有模块，改为消费 Kernel）
  Memory/State · Tool Registry · Scheduler · Permission · Observability

L2 Agent Harness（新增，补齐缺口 A）
  Planner · ContextBuilder · ToolDispatcher · Observer · Terminator
```

原则一句话：**内核提供事实，能力层只做决策与执行；能力层不允许自己造身份、自己记账、自己写审计。**

### 4.2 KernelContext

把现在的 `IdentityContext` 扩成唯一入口对象：



```
@dataclass(frozen=True, slots=True)
class KernelContext:
    tenant_id: str
    user_id: str
    subject: str
    scopes: frozenset[str]
    policy_version: str
    trace_id: str          # 贯穿 task → step → event → span → meter
    request_id: str
    quota_snapshot: QuotaSnapshot
```

规则：所有公开入口（API、Worker、Trigger、Benchmark Runner）只接受 `KernelContext`；任何模块不得从 payload 里读 `tenant_id`。这一条要写进 lint 规则或契约测试。

### 4.3 Meter：提交时计量，而不是事后统计

这是 "成本账" 能不能成立的分水岭。做法：



1. 每次外部消耗产生一条 `MeterEvent`（unit: `input_token` / `output_token` / `tool_call` / `storage_byte` / `wall_ms`）。

2. `MeterEvent` 与业务事件**在同一事务**写入。先记账再提交，不允许 "先干活后补账"。

3. 单价在写入时固化为快照（`unit_price_micros` + `price_version`），金额由 projection 用 `quantity × unit_price_micros` 计算。单价调整不追溯历史，重放也不依赖运行时配置。

4. `usage_ledger` 是 projection，按 `(tenant, task, day)` 聚合，可从事件重建。账本错了可以重放，不能改行。

这样 "这个任务花了多少钱" 是可重放的推导结果，不是另一套统计系统。

### 4.4 AuditChain：让 "可审计" 变成可验证



* `audit_log` 增加 `prev_hash`、`entry_hash`、`chain_id`（按 tenant 分链）。

* `entry_hash = sha256(prev_hash || canonical(entry))`；定期把链头写入对象存储，作为外部锚点。

* 新增 `GET /v1/audit/verify?tenant_id=&from=&to=`，返回链完整性结论与断点位置。

* 审计范围扩到：策略变更、配额变更、审批决策、工具授权拒绝、跨租户访问尝试。

动机很实际：客户不会相信 "我们记了日志"，但会接受 "你可以自己验"。

### 4.5 Tenant / Quota：准入控制



* `tenants` 表：`id / name / plan / isolation_mode / status / created_at / key_id`。

* `tenant_quotas`：`max_concurrent_tasks / max_tasks_per_day / max_tokens_per_month / max_cost_micros_per_month / max_storage_bytes`。

* 三层预算，粒度不同，不要混：



| 层      | 检查点                              | 作用        |
| ------ | -------------------------------- | --------- |
| Quota  | 创建任务 / 领取 Attempt 前              | 拒绝入口，防止雪崩 |
| Budget | 每个 step 前（现有 `domain/budget.py`） | 单任务不超支    |
| Ledger | 每次提交时累计                          | 事后对账、月度结算 |

现在只有中间一层。补上下两层，成本治理才闭环。

### 4.6 PolicyBundle



* `policy_bundles` 表：`id / tenant_id / version / rules_json / effective_from / checksum`。

* 判定输入从 "scope + owns" 扩为 `(principal, action, resource, risk_tier, context)`。

* 规则至少支持：允许 / 拒绝、风险等级阈值、必需审批人数、可访问的 tool 集合、egress 白名单。

* 策略变更本身产生审计事件；`policy_version` 进 `KernelContext`，事件里留版本号，保证 "当时是按哪版策略放行的" 可追溯。

## 5. 五条能力各自要补的最小闭环

### 5.1 Memory / State



1. `harness/context.py`：`ContextBuilder`，输入 state + 记忆召回 + artifact 引用 + 工具 schema，输出受 token 预算约束的 prompt。超预算按 "系统约束 > 当前目标 > 最近观察 > 检索记忆 > 历史摘要" 优先级裁剪。

2. 记忆写入策略：只写 "可复用事实"（用户偏好、结论、失败教训），不写原始观察；写入前查重，冲突走 `memory/store.py` 已有的冲突更新。

3. Checkpoint 触发从 "每 N 次模型调用" 改为 "每 N 个事件 + 工具步后必存"。

4. 新增契约测试：同一事件流两次重放，`state_hash` 必须一致；记忆召回不得跨 tenant。

### 5.2 Tool Registry



1. 远程 MCP transport（stdio + streamable HTTP），带 connect/call 超时与取消传播。

2. 工具生命周期：`deprecated_at`、`replaced_by`、兼容窗口；registry 拒绝无兼容窗口的破坏性变更。

3. 凭据代持：`CredentialBroker.get(ctx, tool, scope)`，工具 handler 不接触明文 secret。

4. egress 白名单进 `PolicyBundle`，由 Tool Gateway 在调用前强制。

5. tool 级并发 / 速率限制，超限返回显式 `RateLimited`，不静默排队。

### 5.3 Scheduler



1. 触发源统一：API /cron/event /webhook 四类都走 `TriggerService.enqueue(trigger, ctx)`，触发器本身有 tenant 归属和配额。

2. `task_attempts` 增加 `priority`、`run_at`；claim 查询按 `(priority desc, run_at asc)` 排序。

3. 公平性：per-tenant 在飞上限 + 轮转权重，避免单租户饿死其他租户。

4. 准入：创建任务前查 `Quota`，超限返回 `QuotaExceeded`（4xx，不是 500）。

5. 取消传播：`CancelToken` 进模型与工具调用；`loop.py` 从 "step 前检查" 改为 "step 中可中断"。

### 5.4 Permission



1. `BundlePolicyEngine` 替换 `DefaultPolicyEngine`，保留旧实现作为默认包。

2. 风险分级：工具声明 `risk_tier`（read /write/irreversible），策略按 tier 决定是否需要审批、需要几人。

3. 审批升级：TTL 过半未决策 → 升级给第二审批人；过期 → 任务进入 `WAITING_APPROVAL_EXPIRED`，不是静默失败。

4. OIDC/RS256 + key rotation，HS256 只留本地开发。

5. 审计链与 verify API（见 4.4）。

### 5.5 Observability



1. 每 step 一个 span，`trace_id` 与 `KernelContext` 同源；span attributes 含 tenant/task/step/tool/model/tokens/cost。

2. Metrics：`aegis_queue_depth`、`aegis_step_latency_p95`、`aegis_task_failure_total{reason}`、`aegis_cost_micros_total{tenant}`、`aegis_tool_error_total{tool}`。

3. trace ↔ eval：benchmark 结果记录 `runtime_version` + `harness_version` + `policy_version`，与 trace\_id 关联；CI 里对基线用例做回归门禁。

4. 诊断面：按 trace\_id 还原 "这次任务每一步看到了什么、调了什么、花了多少"。

## 6. 新增不变量（都要有测试）



1. 任何模块不得从请求体读取 tenant\_id；只能来自 `KernelContext`。

2. 每条 `MeterEvent` 必与同 task 的业务事件同事务；不存在 "有消耗无事件"。

3. `usage_ledger` 可从事件全量重建，重建结果与聚合表一致。

4. 审计链任一行为被修改，`verify` 必须在首次断点处报错。

5. 配额超限的任务不会被创建，返回 4xx 且不产生 Attempt。

6. 同一租户并发任务数不超过 `max_concurrent_tasks`。

7. 工具调用前必须通过 egress 白名单；未声明的出口返回 `EgressDenied`。

8. 取消请求在 1 个 step 内生效（模型调用可中断）。

9. 记忆召回结果必须满足 `tenant_id` 与 `user_id` 双重匹配。

10. 三版本号（runtime /harness/policy）必须出现在每条任务终态记录中。

## 7. 分期

### K1・内核地基（1–2 周）

交付：`KernelContext` 替换 `IdentityContext` 入口；`tenants` / `tenant_quotas` 表；`MeterEvent` + 同事务写入；`usage_ledger` projection；审计哈希链 + verify API。

验收：两个租户并发跑同一 fixture，账本能对到单条事件；手工改一行审计，`verify` 报断点；配额超限返回 4xx 且无 Attempt。

### K2・策略与调度（2–3 周）

交付：`PolicyBundle` + `BundlePolicyEngine` + 风险分级；审批升级路径；cron/event 触发器；`priority` + `run_at` + 租户公平性；取消传播。

验收：同一租户灌 200 个任务，另一租户 P95 排队时间不超过基线的 1.5 倍；审批超时自动升级并有审计记录；cron 触发的任务与 API 任务共用同一事件模型。

### K3・观测与多机（3–4 周）

交付：step 级 span；Prometheus metrics；trace ↔ benchmark 关联；远程 MCP transport；多 worker 跨进程 claim 压测。

验收：任取一条失败任务，能从一个 trace\_id 还原完整因果链；CI 对基线用例做回归门禁；两机三 worker 压测无重复副作用。

### 先不做

计费发票与支付通道、跨区域容灾、可视化 DAG 编辑器、K8s 原生调度、多模态输入。这些都不解决 "可托管" 的核心承诺，早做只会摊薄主线。

## 8. 一句话总结这次调整

原来的设计是 "一个很扎实的持久化执行内核 + 五个各自为战的能力模块"。

调整后是 "一个内核统一提供身份、配额、账本、审计，五条能力只消费内核，外加一层真正的 agent harness"。

前者证明的是**工程能力**；后者才构成**可托管的 runtime**。