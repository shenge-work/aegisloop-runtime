# ADR 0007: 基准与运行时共用 TaskRunner 执行路径

- 状态：已采纳
- 日期：2026-12-03

## 背景

B-001 前两刀让 H1/H2 的差异从提示词变成代码：工具集、上下文、记忆、技能、Artifact 外置和审批都由 `features` 驱动。但 `benchmark/runners/live_agent.py` 仍维护自己的 `for step in ...` 循环、自己的事件提交顺序和审批恢复逻辑；生产 `TaskRunner` 走 PostgreSQL 事务、租约 fencing 与 `PostgresTaskProjector`。

这带来两个问题：

- 基准跑出来的事件序列只能证明 benchmark 循环正确，不能证明生产循环正确；
- 两套循环各自处理审批挂起、工具失败、预算和终态，容易在一边修了、另一边没修。

直接把 benchmark 接到 PostgreSQL 也不合适：矩阵要反复跑 96 组，需要隔离 schema、清理数据和额外迁移，工作量和外部依赖都超出这轮。

## 决策

1. **把 `EventStore` 与 `AttemptStore` 抽成 `TaskRunner` 的可注入端口。** 构造函数新增 `event_store`、`attempt_queue`；二者同时提供时，`_load` 直接读注入的 `EventStore`，`_commit` 用 `FencedEventStore(event_store, attempt_queue)` 提交，不再创建 PostgreSQL session，也不调用 `PostgresTaskProjector`。
2. **PostgreSQL 路径保持不变。** `sessionmaker` 仍在，未注入端口时走原来的 `PostgresEventStore` + `PostgresAttemptQueue` + projector；既有集成测试继续覆盖租约、事务与账本。
3. **基准直接构造生产 `TaskRunner`。** `live_agent.run_case` 用 `InMemoryEventStore` + `InMemoryAttemptQueue` 创建 `TaskRunner(None, provider, ..., event_store=events, attempt_queue=queue)`，由 `TASK_CREATED`、`queue.claim`、`runner.handle(attempt)` 驱动；不再保留平行循环。
4. **审批恢复仍由 benchmark 注入。** `ApprovalService` 的 `resume` 接收一个可调用对象；benchmark 的 `_BenchmarkApprovalResumer.resume` 追加 `APPROVAL_DECIDED` 并把任务重新入队。生产环境继续用 `PostgresApprovalResumer`。
5. **计量在注入模式下只进内存。** `TaskRunner._commit` 把 `meter_events` 追加到 `self._metered_events`，不写 `meter_events` 表；基准传 `metering=None`，因此不影响评分。生产路径不变。
6. **未知工具也留痕。** `_run_tool` 在注册表查无此工具时先提交 `TOOL_RESULT_COMMITTED`（带错误），再以 `TOOL_NOT_AVAILABLE` 失败，避免“模型发起过、审计里却没有”。

## 备选方案

- **独立 schema + 真实 PostgreSQL runner**：证据最强，但每轮矩阵要建库、迁移、清库，且本地/CI 都依赖 PostgreSQL；这轮不做，留作真实模型跑批的后续选项。
- **继续扩写 `live_agent` 的平行循环**：改动最小，但等于承认两套运行时，和 B-001 的目标相反。
- **抽完整 store/result 端口**：更彻底，但会同时动 projector、计量和结果读取，超出这轮范围；当前只抽事件与 attempt 两个边界。

## 后果

- 基准事件现在由生产 `TaskRunner` 提交，`TOOL_RESULT_COMMITTED`、`APPROVAL_REQUESTED`、`WAITING_APPROVAL`、`TASK_SUCCEEDED` 的顺序与生产一致；H1/H2 的差异仍由 harness 能力决定。
- 注入模式没有 Postgres projector，因此基准的 `state_hash` 来自 reducer 重建，不能当作数据库投影结果的证据；基准报告也不声称覆盖 PostgreSQL 事务语义。
- `meter_events` 在注入模式下不落库，只保留在 runner 实例内存里；如果以后要在基准里核账本，需要另接计量端口。
- `execute.py` 的确定性校准路径仍走 `AgentLoop` + `FakeModel`，它是“报告 schema 与聚合”的校准，不是运行时证据；真实模型跑批走 `live_agent` + `TaskRunner`。
