# ADR 0004: RBAC-lite 与授权裁决

- 状态：已采纳，已实现（五类判定点、`AUTHZ_DECISION` 任务事件、角色继承、租户级动态授权、OIDC group 映射、持久化角色 CRUD；策略表达式未做）
- 日期：2026-12-03
- 关联：ADR 0003 第②条不变量“授权不在模型手里”

## 背景

当前授权是两层：JWT `scopes` 控制能做什么，`PolicyBundle` 控制工具风险是否需要审批，`ToolAccessController` 再按 `tenant_id/user_id` 校验资源归属。缺的是“谁有权发起哪类动作”的角色语义：viewer 能读任务，operator 能创建/取消，approver 能审批但不能代替执行，auditor 能看审计但不能改数据。没有这层，scope 一旦发多就会互相越权。

RBAC-lite 不是完整 RBAC：没有权限表达式、角色 CRUD 后台与持久化授权表。它只回答一个布尔问题——“这个主体，对这个资源，做这个动作，允许/拒绝/需审批”，并让每次裁决可审计。角色继承是固定图，租户授权与 OIDC group 只做配置映射，避免把授权来源散到数据库和多个服务。

## 决策

### 角色与动作

五个角色，固定枚举：

| 角色 | 允许动作 | 明确禁止 |
| --- | --- | --- |
| `owner` | 租户内任务创建/读取/取消、工具调用、审批、审计读取、Artifact 读取 | 跨租户任何动作 |
| `operator` | 任务创建/读取/取消、工具调用、Artifact 读取 | 审批、审计读取 |
| `approver` | 任务读取、审批决定、审计读取（仅审批相关） | 创建任务、工具调用 |
| `viewer` | 任务读取、Artifact 读取 | 创建、取消、工具、审批 |
| `auditor` | 任务读取、审计读取、Artifact 读取 | 创建、取消、工具、审批 |

动作枚举固定为 `task:create`、`task:read`、`task:cancel`、`tool:call`、`approval:decide`、`audit:read`、`artifact:read`。新增动作必须同时更新本表、PDP、事件字段与测试，不允许“先放行再补”。

### 判定顺序

PDP 是纯函数，按固定顺序短路，任一失败即拒绝：

1. **主体认证**：`IdentityContext` 存在且 `tenant_id/user_id` 非空；
2. **角色来源**：JWT `roles` claim（`frozenset[str]`）；OIDC `groups`/`cognito:groups` 经 `AUTHZ_GROUP_ROLE_MAP` 映射后并入；`AUTHZ_ROLE_MAP` 为 `subject -> [role...]` 回退；`AUTHZ_TENANT_ROLE_MAP` 可按租户/主体追加授权，`*` 表示该租户全员；以上都没有则为空角色，默认拒绝；
2.1 **角色继承**：固定图 `owner -> operator/approver/viewer/auditor`、`operator -> viewer`、`auditor -> viewer`；继承只扩展角色集合，动作矩阵仍是唯一许可来源；
3. **动作许可**：角色 × 动作矩阵；
4. **租户边界**：资源 `tenant_id` 必须等于主体 `tenant_id`；
5. **资源归属**：`task:read/cancel`、`tool:call`、`artifact:read` 要求 `identity.owns(resource.tenant_id, resource.user_id)`；`approval:decide` 允许同租户的 approver 对他人任务裁决，但主体不能是任务创建者（四眼分离）；
6. **风险叠加**：动作通过后，工具仍交给 `PolicyBundle` 判 `allow/approve/deny`；RBAC 不允许把 `approve` 降级为 `allow`。

任何一步拒绝都返回 `AuthorizationDecision(allowed=False, reason_code=...)`；对外只暴露统一 `AUTHZ_DENIED`，细粒度原因只进审计，避免泄露资源是否存在。

### 判定点

- API：创建、读取、取消、审批决定、审计读取入口调用 PDP；拒绝映射 403。
- Runner：`ToolDispatcher.assess_for` 在投影可见工具前先做 `tool:call` 判定；拒绝直接 `TASK_FAILED`/`TOOL_FORBIDDEN`，不进入审批。
- `TaskService`：创建任务前判定 `task:create`；租户配额与准入仍在 PDP 之后，避免未授权请求消耗配额。
- Artifact：`ScopedArtifactStore.get` 增加 `artifact:read` 判定，替换当前仅靠 `owns` 的检查。
- `/v1/authz/me` 返回直接角色、继承后的有效角色与动作；`/v1/authz/roles` 返回角色目录与继承关系，仅 owner/auditor 可读。
- 模型永远不参与判定；角色、动作、裁决结果都不进入 prompt。

### 审计

每一次**动作级**裁决（上节五个判定点）追加一条 `authz_decision` 到审计哈希链，字段：`subject`、`tenant_id`、`roles`、`action`、`resource_type`、`resource_id`（可空）、`allowed`、`reason_code`、`policy_version`、`trace_id`。`shadow` 模式下裁决仍放行，但审计写入底层策略结果（deny）与 `shadow` 原因，便于灰度期核对误伤。

任务级动作写 `AUTHZ_DECISION` 任务事件：创建在 `TASK_CREATED` 之后写一条；取消在状态变更之前写一条；读取被拒绝时写一条。**成功的读取不写事件**，因为 SSE 会轮询 GET，逐次记账会制造无限事件流；成功读取只留审计链。事件不进入 `TaskState`，与 `PROMPT_RENDERED` 同属记账事件，`state_hash` 不变。任务创建前的拒绝没有任务可挂，只有审计链。
工具每次实际调用（allow 与 deny）都写一条审计；`shadow` 下工具照常执行，审计记录底层 deny。

工具可见性投影（`bindings_for` 逐个过滤）不逐条写事件，否则一次请求会写出几十条噪声；可见性仍由 scope + 角色矩阵决定，动作级 `tool:call` 在真正调用时落一条。

### 配置与兼容

| 配置 | 默认 | 含义 |
| --- | --- | --- |
| `AUTHZ_MODE` | `enforce` | `shadow` 只记录不拒绝，用于灰度；`enforce` 拒绝 |
| `AUTHZ_ROLE_MAP` | 空 | 本地/测试的 `subject -> roles` JSON；生产走 JWT claim |
| `AUTHZ_TENANT_ROLE_MAP` | 空 | `{tenant: {subject: [roles]}}`，`*` 为该租户全员；按租户动态授权 |
| `AUTHZ_GROUP_ROLE_MAP` | 空 | `{oidc_group: [roles]}`；JWT `groups` 或 `cognito:groups` 映射 |
| `AUTHZ_POLICY_VERSION` | `rbac-lite-v1` | 写入每条裁决，便于回溯 |

本地 `local-dev-token` 映射为 `owner`，保持现有演示可用；生产缺 `roles` 即拒绝。`shadow` 只允许在 `APP_ENV=local` 打开，生产启动时若为 `shadow` 直接失败。

### 失败语义

- 拒绝不创建任务、不写 `TASK_CREATED`、不占配额、不入 attempt。
- 已运行任务的工具调用被拒，写 `TASK_FAILED`，`failure.code=TOOL_FORBIDDEN`，附 `authz_reason`。
- 审批越权返回 403，不消费审批记录；审批仍要求四眼分离，RBAC 通过不等于审批自动通过。

## 后果

- 现有 `scopes` 不退场：scope 是“能力开关”，RBAC 是“角色边界”，两者同时满足才放行。这样迁移期不会因角色缺失把现有调用全部打死。
- 角色来源走 JWT/env 配置，不建角色表；角色目录与有效角色可查询，角色 CRUD 与持久化租户授权留到后续。
- 每个判定点都多一次纯函数调用和一条审计写；以当前任务量可接受，若审计成为瓶颈再批量写，但不得丢拒绝记录。
- `AUTHZ_DECISION` 只记账，类似 `PROMPT_RENDERED`，不改变 `state_hash` 与 `model_calls`。

## 验收

- 角色 × 动作矩阵 35 格单元测试，默认拒绝；跨租户、非属主、创建者自批三组必须拒绝。
- API 403 用例：viewer 创建任务、operator 审批、approver 调工具。
- `shadow` 只记录不拒绝；生产环境 `shadow` 启动失败。
- 审计链 verify 仍通过；拒绝记录的 `reason_code` 可在测试中读到，但 HTTP 响应只有 `AUTHZ_DENIED`。
- 全量测试与 ruff 通过；新增 `docs/evidence/P1-RBAC.md`，追加 `verification-log.md`。

## 未做

角色 CRUD 与持久化租户授权表、策略表达式语言、审批升级链与通知渠道、OIDC group 实时同步（当前只在 token 验证时映射）。
