# Roadmap

详细执行步骤、验证命令和证据要求见 [execution-playbook.md](execution-playbook.md)；真实结果见 [verification-log.md](verification-log.md)。

| 阶段 | 交付 | 状态 | 下一步 / 阻塞 |
| --- | --- | --- | --- |
| E0 | Python、PostgreSQL、干净基线 | IN_PROGRESS | 环境 READY，真实迁移与自检通过；Docker/MinIO 与模型密钥未配置，属可选 |
| D1 | 领域模型、PostgreSQL Repository/EventStore、迁移 | VERIFIED | 契约测试双后端通过；进入 D2 队列与租约 |
| D2 | 队列、Worker、租约、fencing、取消 | VERIFIED | 两进程竞争与迟交被拒已验证；进入 D3 |
| D3 | Agent、Reducer、Checkpoint、Artifact | VERIFIED | 重放一致性已验证；进入 D4 工具幂等 |
| D4 | 工具幂等、副作用恢复、Outbox | VERIFIED | 幂等与对账已验证；进入 D5 MCP 与 Skills |
| D5 | MCP、Skills、权限前过滤 | VERIFIED | 注册表与按需加载已验证；进入 D6 记忆 |
| D6 | 长期记忆与遗忘 | VERIFIED | pgvector 预过滤与遗忘墓碑已验证；进入 D7 |
| D7 | OIDC、ABAC、审批与审计 | VERIFIED | 生产身份、四眼审批、审计已验证；进入 D8 |
| D8 | Provider、Harness、报告与溯源 | VERIFIED（校准路径） | 32 组确定性执行完成；真实模型另需凭据 |
| D9 | 通用端到端演示 | VERIFIED | 五镜头可复跑，恢复哈希一致；进入 D10 |
| D10 | 30min+ 长稳与发布门禁 | VERIFIED | 30 分钟长稳 0 失败；外部 SIGKILL 恢复通过；公开扫描 0 命中；clone 复跑通过；发布 v0.1.0 |

| D11–D12 | 缓冲区：只修可靠性、安全与可复现性缺陷 | NOT_STARTED | P0 缺陷清零后冻结版本，不新增外围功能 |

当前基线：Python 3.12.14，嵌入式 PostgreSQL 16.2 + pgvector 0.6.2，迁移链 `0001`–`0006`；Ruff 通过；真实 PostgreSQL 上 `161 passed, 1 skipped`（跳过项是无数据库时的契约用例）；CI 使用 pgvector 服务跑同一套集成测试；96 组矩阵中 32 组确定性执行，其余依赖真实模型凭据。
