# P1 RBAC-lite 核心：证据

日期：2026-12-03｜ADR：[0004](../adr/0004-rbac-lite.md)

## 已完成

- `security/authz.py`：五角色、七动作固定矩阵；默认拒绝、跨租户拒绝、非属主拒绝、创建者自批拒绝；`owner/operator/viewer/auditor` 可按矩阵读取 Artifact，approver 不可。
- **角色继承**：固定图 `owner -> operator/approver/viewer/auditor`、`operator -> viewer`、`auditor -> viewer`；`effective_roles()` 展开后仍只按矩阵授权。
- **租户级动态授权**：`AUTHZ_TENANT_ROLE_MAP`（`{tenant: {subject: [roles]}}`，`*` 为该租户全员）在 PDP 内合并；跨租户不生效。
- **OIDC group 映射**：JWT `groups` 或 `cognito:groups` 经 `AUTHZ_GROUP_ROLE_MAP` 映射后并入 `roles`；`roles` claim 与 group 映射取并集。
- **角色管理面**：`GET /v1/authz/me` 返回直接角色、继承后的有效角色与动作；`GET /v1/authz/roles` 返回角色目录/继承/动作，仅 owner/auditor + `audit:read` 可读。角色 CRUD 与持久化授权表未做，避免读接口扩权。
- **`AUTHZ_DECISION` 任务事件**：任务创建在 `TASK_CREATED` 后写一条；取消在状态变更前写一条；读取被拒时写一条。成功读取不写事件，避免 SSE 轮询制造无限流。事件不进 `TaskState`，`state_hash` 不变。
- **shadow 审计**：`AuthzDecision` 保留 `policy_allowed/policy_reason`；shadow 放行但审计写底层 deny，任务事件同时带 `effective_allowed=true/shadow=true`。
- **工具逐调用 allow 审计**：`McpGateway.invoke` 在授权通过后写 `tool:<name>/allow`；拒绝仍写 deny；shadow 下工具执行、审计写 deny。RBAC 与 scope 两层都过才写 allow。
- 判定点：任务创建/读取/取消、`tool:call`、`approval:decide`、`artifact:read`、`audit:read` 五类入口全部接入。
- `api/app.py` 与 `execution/daemon.py` 都构造带租户授权的 `Authorizer`；daemon 的 `ApprovalService` 此前漏注入，已补。
- `.env.example`：`AUTHZ_MODE`、`AUTHZ_ROLE_MAP`、`AUTHZ_TENANT_ROLE_MAP`、`AUTHZ_GROUP_ROLE_MAP`、`AUTHZ_POLICY_VERSION`；启动时全部校验，非法 JSON/未知角色 fail closed。

## 验证

- `tests/security/test_authz_rbac.py`：35 格矩阵、默认拒绝、跨租户、非属主、租户内审计读、自批拒绝、shadow、role map/tenant map 解析、服务边界、`AUTHZ_DECISION` 创建/取消/拒绝、shadow 审计，共 53 passed。
- `tests/security/test_production_identity.py`：新增 OIDC group -> 角色用例，含继承展开。
- `tests/security/test_tool_access.py`：viewer 不可见/不可调、owner scope 过滤。
- `tests/security/test_artifact_scope.py`：artifact 角色拒绝。
- `tests/contract/test_mcp_gateway.py`：新增 allow 审计与 shadow 工具审计，拒绝审计仍只一条。
- `tests/integration/test_authz_api.py`：viewer 创建 403、operator 创建 201、viewer 有 audit scope 仍 403、`/authz/me` 有效角色、`/authz/roles` owner 可读/viewer 403。
- 全量 `434 passed, 1 skipped`（原 421）；ruff check/format 干净。

## 还没做

- 角色 CRUD 与持久化租户授权表：当前授权来自 JWT 与启动配置，改授权需重载配置/重新签发 token。
- OIDC group 实时同步：只在 token 验证时映射，group 变更后要等下一次签发。
- 策略表达式语言、审批升级链与通知渠道。
