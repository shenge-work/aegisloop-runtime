# P1 RBAC 持久化授权与角色 CRUD

日期：2026-12-03
状态：DONE

## 落地

- 新增 `authz_grants` 表（迁移 `0015_grants`）：`tenant_id + subject + role` 主键，记录 `granted_by` 与 `created_at`。
- `InMemoryRoleGrantStore` 与 `PostgresRoleGrantStore` 同接口：`grant`（upsert）、`revoke`、`list_grants`、`all_grants`。
- `RoleGrantService` 负责校验：仅 `owner` 且有 `audit:read` 可写；不能跨租户授予；未知角色 409；撤销不存在 404。
- `Authorizer.replace_tenant_role_map` 接受持久化快照；`refresh()` 把配置基线 + DB grants 合并后替换。授权判定仍是同步纯函数，不引入 DB 调用。
- API：
  - `POST /v1/authz/grants` 授予；
  - `DELETE /v1/authz/grants/{tenant_id}/{role}?subject=...` 撤销；
  - `GET /v1/authz/grants/{tenant_id}?subject=...` 列表；
  - 每次写入追加 `role:grant` / `role:revoke` 审计。
- API 启动时在 lifespan 里 `refresh`，PG 与内存后端都接线；写入后同进程立即 refresh，`/v1/authz/me` 可见新角色。

## 验证

```bash
PYTHONPATH=src:. .venv/bin/python -m pytest \
  tests/unit/test_role_grants.py tests/integration/test_role_grants_api.py -q -o addopts=""
# 5 passed
AEGISLOOP_TEST_DATABASE_URL=...aegisloop_o1 \
  .venv/bin/python -m pytest tests/integration/test_role_grants_postgres.py -q -o addopts=""
# 1 passed
AEGISLOOP_TEST_DATABASE_URL=...aegisloop_o1 \
  .venv/bin/python -m pytest -o addopts="" -q
# 459 passed, 1 skipped
```

覆盖：授予 operator 后有效角色变为 operator+viewer 且 `task:create` 放行；撤销后回空；跨租户授予/读取 403；未知角色 409；API 授予→whoami→撤销全链路；PG 持久化后重建 Authorizer 快照。

## 边界

- 多进程/多实例不会自动感知 DB 变更；本进程写入后即时 refresh，其它实例需重启或后续加周期 refresh/通知。当前 daemon 启动时会重建快照。
- 未做策略表达式语言与审批升级链。
