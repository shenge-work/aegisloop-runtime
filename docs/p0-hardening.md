# P0 加固清单

本文把“机制已成立、产品闭环未成立”的差距拆成五个可执行工作包。每个包都给出改动文件、表/事件、测试和验收命令，完成后把证据追加到 [verification-log.md](verification-log.md)。

当前状态：**P0-0 至 P0-4 已全部落地并验证。**

## 差距摘要

| 能力 | 现状 | 差距 |
| --- | --- | --- |
| 任务终态 | 事件有 SUCCEEDED/FAILED，任务行可投影 | 已补齐；审批门禁仍会停在 RUNNING |
| 单步长任务 | handler 只在开始前心跳一次 | 已改为后台续租 + 步超时 |
| 预算 | `budget` 只写进 TASK_CREATED | 已补齐调用前拦截与 token/成本记账 |
| 任务入口 | `POST /v1/tasks` 只建任务 | 已改为同事务入队；常驻 worker 已接上 |
| 30 分钟证据 | 1800 秒跑 3050 个短任务 | 31 分钟单任务脚本与真实运行 |

## P0-0 任务终态闭环（已完成）

**目标**：任何一次正常结束或失败，都要在 `tasks` 行留下终态，而不是永远 PENDING。

改动：

- `src/aegisloop/domain/enums.py`：新增 `TASK_SUCCEEDED`、`TASK_FAILED`、`APPROVAL_REQUESTED`、`APPROVAL_EXPIRED`。
- `src/aegisloop/domain/state_machine.py`：补 `PENDING→FAILED`、`WAITING_APPROVAL→FAILED`；新增 `next_task_status(current, event_type, payload)`，把事件映射为任务行状态。
- `src/aegisloop/domain/reducer.py`：`TaskState` 增加 `failure`；处理成功、失败、审批请求/决定/过期。
- `src/aegisloop/application/ports.py`：新增 `TaskProjector` 协议。
- `src/aegisloop/infrastructure/persistence/projection.py`：新增 `PostgresTaskProjector`，同一事务内 `SELECT ... FOR UPDATE` 后带 version 条件更新任务行。
- `src/aegisloop/execution/fenced.py`：事件追加后调用投影器。
- `demo/worker.py`：领取时提交 `TASK_STARTED`，正常结束提交 `TASK_SUCCEEDED`。

测试：

- `tests/unit/test_task_terminal_states.py`：状态映射、失败原因、审批分支、checkpoint 往返。
- `tests/integration/test_task_projection.py`：start→RUNNING、success→SUCCEEDED、审批过期→FAILED、投影随事务回滚。

验收：

```bash
.venv/bin/python -m pytest tests/unit/test_task_terminal_states.py -q
AEGISLOOP_TEST_DATABASE_URL="$(.venv/bin/python scripts/dev_db.py --url-only)" \
  .venv/bin/python -m pytest tests/integration/test_task_projection.py -q
```

已知遗留：审批门禁镜头以退出码 3 结束时不发终态事件，任务行停在 RUNNING。这不是 P0-0 的缺陷，归入 P0-3 的审批 sweeper 处理。

## P0-1 租约生命周期（已完成）

**目标**：单个 handler 运行超过租约时长也不会丢租约；租约真丢时立即取消工作并拒绝提交。

改动：

- `src/aegisloop/core/config.py`：新增 `lease_seconds=60`、`heartbeat_interval_seconds=20`、`step_timeout_seconds=45`、`worker_concurrency=4`，并校验 `heartbeat < lease/2`、`step_timeout < lease`。后续已把默认步超时调到 300s 并与租约解耦，见下文“单步超时落地（补）”。
- `src/aegisloop/execution/lease_keeper.py`：后台周期心跳、丢失标记、`assert_alive()`、`wait_lost()`。
- `src/aegisloop/execution/worker.py`：claim → mark_running → LeaseKeeper → handler 与 lost 竞速 → complete；丢失时取消 handler 并抛 `StaleFencingToken`。
- `src/aegisloop/execution/loop.py`：每步先查 `CANCELING`，模型调用包在 `asyncio.timeout`，超时转 `StepTimeout`。
- `src/aegisloop/infrastructure/persistence/tables.py`、`migrations/versions/0007_lease_heartbeat.py`：`task_attempts.last_heartbeat_at`。

测试：

- `tests/recovery/test_lease_keeper.py`：跨心跳续租、心跳失败、长 handler 保活、租约被抢时取消、step timeout 不提交事件、CANCELING 不调用模型。

验收：

```bash
.venv/bin/python -m pytest tests/unit tests/recovery -q
AEGISLOOP_TEST_DATABASE_URL="$(.venv/bin/python scripts/dev_db.py --url-only)" \
  .venv/bin/python -m pytest tests/integration/test_task_projection.py tests/recovery/test_attempt_queue.py -q
AEGISLOOP_DATABASE_URL="$(.venv/bin/python scripts/dev_db.py --url-only)" \
  .venv/bin/python -m demo.run_demo
```

## P0-2 预算强制与记账（已完成）

**目标**：预算从“请求里的一个字段”变成每一步都执行的硬约束，并能回答一次任务花了多少 token / 多少钱。

范围只做两件事：调用前拦截、调用后记账。不做动态调价、不做跨任务配额。

改动：

- `src/aegisloop/domain/reducer.py`
  - `TaskState` 增加 `budget: dict[str, int]`、`tokens_used: int`、`tool_calls_used: int`、`cost_micros: int`。
  - `TASK_CREATED` 写入 budget；`MODEL_RESULT_COMMITTED` 累加 usage；`TOOL_RESULT_COMMITTED` 累加一次工具调用。
  - `to_dict/from_dict` 对旧 checkpoint 用 `data.get(...)` 兼容。
- `src/aegisloop/application/ports.py`
  - `ModelProvider.invoke` 的返回约定增加可选 `usage`：`{"input_tokens": int, "output_tokens": int, "cost_micros": int}`。
- 新增 `src/aegisloop/domain/budget.py`：`ensure_model_budget` 检查 `tokens_used < max_tokens`，`ensure_tool_budget` 检查 `tool_calls_used < max_tool_calls`；超限抛 `BudgetExhausted`（在 `domain/errors.py` 新增）。
- `src/aegisloop/execution/loop.py`
  - 每步先查模型预算；耗尽时先提交 `TASK_FAILED`（`failure.code=BUDGET_EXHAUSTED`）；`MODEL_RESULT_COMMITTED` 的 payload 带规范化 `usage`。
- `src/aegisloop/infrastructure/models/openai_compat.py`
  - 读取响应 `usage`，按 `llm_input_usd_per_million` / `llm_output_usd_per_million` 换算 `cost_micros`；单价默认 0 时只记 token，不伪造成本。
- `migrations/versions/0008_budget_usage.py`
  - `tasks` 增加 `tokens_used bigint not null default 0`、`tool_calls_used int not null default 0`、`cost_micros bigint not null default 0`。
  - `PostgresTaskProjector` 同步写这三列，便于控制台直接查询。
- `src/aegisloop/application/tasks.py`：创建时校验 budget 的值为非负整数。

测试：

- `tests/unit/test_budget_guard.py`：token 用尽前拒绝下一次模型调用；工具预算为 0 时第一次工具调用即失败；记账累加正确。
- `tests/integration/test_budget_projection.py`：`max_tool_calls=0` 时任务失败，任务行 `tokens_used` 与事件流一致，且没有工具结果事件。
- `tests/unit/test_openai_provider.py`：provider 按配置单价换算 `cost_micros`。

验收：

```bash
.venv/bin/python -m pytest tests/unit/test_budget_guard.py -q
AEGISLOOP_TEST_DATABASE_URL="$(.venv/bin/python scripts/dev_db.py --url-only)" \
  .venv/bin/python -m pytest tests/integration/test_budget_projection.py -q
```

手工验收：创建 `budget={"max_tokens": 1000, "max_tool_calls": 0}` 的任务，第一次工具调用前应得到 `TASK_FAILED`，`failure.code=BUDGET_EXHAUSTED`，且没有工具结果事件。

## P0-3 任务入口与常驻运行时（已完成）

**目标**：`POST /v1/tasks` 返回后任务真的会被执行；进程常驻时租约回收、outbox、审批过期都自动发生。

改动：

- `src/aegisloop/infrastructure/persistence/postgres.py`
  - `PostgresUnitOfWork` 暴露 `attempts`，与 `tasks/events/outbox` 共用同一 session；`enqueue` 接受可选 session。
  - 同一事务内插入 attempt，避免“任务建了但没入队”。
- `src/aegisloop/infrastructure/persistence/in_memory.py`：同步暴露 `attempts`，保持测试等价。
- `src/aegisloop/application/tasks.py`：`create_task` 在同一 UoW 内 `attempts.enqueue(task.id)`；`cancel_task` 已在事务后取消 attempt，保持不变。
- `src/aegisloop/execution/worker.py`
  - `AgentWorker.run_forever(poll_interval)`：无任务时休眠，收到停止信号后等在跑的任务结束。
  - `main()` 改为读取 `Settings`，构建数据库、provider、artifact store、checkpoint store，启动 `WorkerPool`。
- 新增 `src/aegisloop/execution/pool.py`：按 `worker_concurrency` 起 N 个 `run_forever`，统一 `stop()`。
- 新增 `src/aegisloop/execution/runner.py`：`TaskRunner` 加载事件状态、提交 `TASK_STARTED`、逐步调用模型并在结束时提交 `TASK_SUCCEEDED`；未接工具注册表时，工具调用失败关闭。
- 新增 `src/aegisloop/execution/daemon.py`：一个事件循环里跑 WorkerPool + `Reaper`（每 `reaper_interval_seconds`）+ `OutboxDispatcher.drain()`（每 `outbox_interval_seconds`）+ 审批过期扫描（每 `approval_sweep_interval_seconds`）。
- 新增 `src/aegisloop/execution/approval_sweeper.py`：把超过 TTL 的 pending 审批标记 `EXPIRED`，给任务追加 `APPROVAL_EXPIRED` 并投影为 FAILED。
- `src/aegisloop/core/config.py`：新增 `worker_poll_interval_seconds=2`、`reaper_interval_seconds=30`、`outbox_interval_seconds=10`、`approval_sweep_interval_seconds=60`、`worker_id_prefix`。
- `docker-compose.yml`：新增 `worker` 服务，命令 `aegisloop-worker`，与 `api` 共用数据库；worker 不暴露端口。

表与约束：

- `task_attempts` 增加部分唯一索引，保证一个任务同时只有一个打开中的 attempt：

```sql
CREATE UNIQUE INDEX uq_task_open_attempt ON task_attempts (task_id)
WHERE status IN ('QUEUED', 'LEASED', 'RUNNING', 'RETRY_SCHEDULED');
```

- 审批过期不新增表；复用 `approvals` 的 `expires_at`，过期事件进 `task_events`。

测试：

- `tests/integration/test_task_enqueue_on_create.py`：POST 后 attempt 存在且状态 QUEUED；重复 `client_request_id` 不重复入队。
- `tests/recovery/test_worker_pool.py`：两个 worker 并发 claim 同一任务只有一个成功；停止信号后不再 claim。
- `tests/integration/test_approval_sweeper.py`：过期审批写 `APPROVAL_EXPIRED`，任务行 FAILED。
- `tests/integration/test_outbox_drain.py`：`task.created` 消息在 dispatcher 运行后被确认。
- `tests/integration/test_task_enqueue_on_create.py`：重复入队触发唯一索引冲突并转为 Conflict。

验收：

```bash
AEGISLOOP_TEST_DATABASE_URL="$(.venv/bin/python scripts/dev_db.py --url-only)" \
  .venv/bin/python -m pytest tests/integration/test_task_enqueue_on_create.py \
    tests/recovery/test_worker_pool.py tests/integration/test_approval_sweeper.py \
    tests/integration/test_runtime_daemon.py -q
AEGISLOOP_DATABASE_URL="$(.venv/bin/python scripts/dev_db.py --url-only)" \
  .venv/bin/python -m aegisloop.execution.worker
# 另一个终端
curl -s -X POST localhost:8000/v1/tasks -H 'authorization: Bearer local-dev-token' \
  -H 'content-type: application/json' \
  -d '{"goal":"demo enqueue","client_request_id":"p0-3-demo"}'
```

预期：不手工入队，任务在数秒内从 PENDING 变 SUCCEEDED；审批门禁任务最终进入 FAILED（`APPROVAL_EXPIRED`），不再永久 RUNNING。

## P0-4 单个任务 30 分钟证据（已完成）

**目标**：证明“一个任务连续运行 30 分钟以上”仍然保住租约、能断点恢复、最终有终态。

不改运行时，只加一个可复跑的长时间脚本与证据归档。

改动：

- 新增 `scripts/soak_single_task.py`
  - 用 `SlowModel` 每步 `await asyncio.sleep(step_seconds)`；默认 `step_seconds=75`、`steps=25`，总时长约 31 分钟。
  - 运行时参数：`lease_seconds=180`、`heartbeat_interval_seconds=60`，心跳间隔小于租约一半。
  - 走真实 `TaskRunner` 与 `WorkerPool`：任务由 API 同事务入队的 attempt 启动，每步提交 `MODEL_RESULT_COMMITTED`，最后 `TASK_SUCCEEDED`。
  - 记录：开始/结束时间、步数、模型调用数、事件数、序号是否连续、`tokens_used`、任务行状态。
- `Makefile` 增加 `soak-single` 目标，默认 `--minutes 31 --step-seconds 75`。
- 真实运行输出归档到 `docs/evidence/P0-4-single-30min.json`；`verification-log.md` 追加结论。

测试：

- `tests/integration/test_runtime_daemon.py` 已覆盖同一执行路径：创建任务后无需手工入队，pool 跑到 `SUCCEEDED`，事件与用量正确。
- 31 分钟脚本不放进默认测试套件，避免 CI 被墙钟拖住；用 `make soak-single` 手动执行并归档证据。

验收：

```bash
make soak-single
```

通过标准：单任务 wall time ≥ 1800 秒；事件序号无缺口；最终 `tasks.status=SUCCEEDED`；`tokens_used` 与模型调用数匹配。

实测（2026-12-03，独立库 `aegisloop_soak`）：

- task `99459dd5-33f5-424e-8f6b-bcaa160ef2fe`，`wall_seconds=1880.9`，25 步 × 75 秒。
- 事件 28 条，`min_seq=1`、`max_seq=28`、`distinct_seq=28`，无缺口。
- 25 条 `MODEL_RESULT_COMMITTED`，`tokens_used=15000`，即每次 600 token；`tool_calls_used=0`。
- 最终 `tasks.status=SUCCEEDED`，`TASK_SUCCEEDED` 1 条。
- 证据归档 `docs/evidence/P0-4-single-30min.json`。

说明：这次运行启动于 A2-001 代码合入前，因此事件里没有 `PROMPT_RENDERED`；这不影响 P0-4 的验收口径（租约、连续事件、终态与用量）。A2-001 的输入落事件另由 `A2-001.md` 与全量测试证明。

边界：这次证据是**不中断的 31 分钟**，不是“长任务中途被杀再恢复”。短任务的外部 `SIGKILL` 恢复已由 D10-002 证明。

### 长任务中途被杀恢复（补）

2026-12-03 补了“长任务形态 + 外部 SIGKILL”的组合，但不重复等待 31 分钟：

- `demo/scenario.py` 的脚本模型支持 `total_steps > 3`：前两步仍是 `search_documents` / `write_report`，中间插入 `continue`，最后一步收尾。
- `demo/worker.py` 新增 `--max-model-steps`；`demo/external_kill.py` 新增 `steps` / `pause_after` 参数。
- 新集成用例跑 25 步任务，在第 7 条事件后从外部 `SIGKILL`，7 秒后 reap，再起一个 worker；最终 30 条事件无缺口，`state_hash` 与同配置参考任务一致。
- 这证明“多步长任务中途被杀 → 新 worker 从事件流恢复”与短任务用的是同一套租约/fencing/重放；31 分钟墙钟仍由 P0-4 单独证明，两者不混写成一个结论。

```bash
URL="postgresql+asyncpg://postgres@/aegisloop?host=$PWD/.dev/pgdata"
AEGISLOOP_TEST_DATABASE_URL="$URL" PYTHONPATH=src \
  .venv/bin/python -m pytest -o addopts="" -q tests/integration/test_external_kill.py
# 2 passed in 17.21s
```

### 单步超时落地（补）

2026-12-03 把 `STEP_TIMEOUT_SECONDS` 从“只有配置”接到 runner：

- 模型调用和工具调用各自套一层 `asyncio.timeout`，默认 `300s`。
- 模型超时：提交 `TASK_FAILED`，失败码 `STEP_TIMEOUT`，带 `step_seq` 和实际限值。
- 工具超时：不伪造工具结果，提交 `RECONCILE_REQUIRED`，带工具名和限值；远端是否已执行未知，必须人工对账。
- 超时与租约解耦：心跳在长步骤期间继续续租，所以步骤长度不必小于 `lease_seconds`；真实 provider 下要求 `STEP_TIMEOUT_SECONDS > LLM_TIMEOUT_SECONDS`，让 provider 自己的 socket 超时先触发。fake provider 不受这条约束，避免两机压测的 `STEP_TIMEOUT_SECONDS=5` 失效。
- 新增两条集成用例：模型永久阻塞、工具永久阻塞；单跑 `11 passed`（含原 harness 用例）。

## 与 Lessie 的取舍

只借三类通用设计，不引入其业务代码、字段或 Prompt：

- 队列公平：P0-3 的 `uq_task_open_attempt` 与 worker pool 先保证“同一任务不重复执行”，租户配额留到 P1。
- 断点续传：现有 `GET /v1/tasks/{id}/events?after=` 已是 SSE 的基础；P1 再做 `Last-Event-ID` 重连。
- 并行 DAG：当前 loop 是串行单步，先不引入 LLMCompiler 式并行，避免和事件溯源的单写序列冲突。

## 执行顺序与提交

1. P0-2 预算：先改 reducer 与 loop，再补迁移和投影，最后跑预算测试。
2. P0-3 运行时：先做同事务入队，再做 pool/daemon，最后接审批 sweeper。
3. P0-4 证据：前两项稳定后再跑 31 分钟，避免用未加固的运行时产出无效证据。

每个包完成即提交一次，提交信息带 `p0-2`、`p0-3`、`p0-4` 前缀；`verification-log.md` 与本文状态同步更新。
