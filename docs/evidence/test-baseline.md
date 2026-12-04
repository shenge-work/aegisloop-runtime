# 交付基线：544 项测试与五镜头实跑记录

日期：2026-12-04｜运行提交：`4599bdd`（工作区含 5 个未提交改动 + 1 个未跟踪文件）｜执行人：MainAgent

这份文件是原始记录，不是结论摘要。所有数字都能在 `docs/evidence/raw/` 里找到对应文件。

## 一、环境

| 项 | 值 |
| --- | --- |
| 操作系统 | macOS 14.5（arm64，Apple Silicon） |
| Python | 3.12.14（`.venv`） |
| PostgreSQL | 16.2 嵌入式（`pgserver`，socket 在 `.dev/pgdata`） |
| pgvector | 0.6.2 |
| 迁移 head | `0018_event_notify` |
| 测试库 | 一次性库 `aegisloop_verify`（本轮新建，跑完保留以便复查） |

## 二、命令与结果

```bash
# 一次性库
.venv/bin/python scripts/dev_db.py --sql "DROP DATABASE IF EXISTS aegisloop_verify"
.venv/bin/python scripts/dev_db.py --sql "CREATE DATABASE aegisloop_verify"
SOCK=$(.venv/bin/python scripts/dev_db.py --url-only | sed 's/.*host=//')
URL="postgresql+asyncpg://postgres@/aegisloop_verify?host=$SOCK"
AEGISLOOP_DATABASE_URL="$URL" .venv/bin/alembic upgrade head

# 全量
AEGISLOOP_TEST_DATABASE_URL="$URL" AEGISLOOP_DATABASE_URL="$URL" \
  .venv/bin/python -m pytest -q --junitxml=docs/evidence/raw/pytest-544.xml
```

| 指标 | 值 |
| --- | --- |
| 用例总数 | 544 |
| 通过 | 543 |
| 失败 | 0 |
| 错误 | 0 |
| 跳过 | 1（`test_one_hundred_concurrent_claims_yield_one_lease[memory]`：内存队列无行锁，属预期） |
| 耗时 | 34.58s（JUnit 记录） |
| 退出码 | 0 |
| 静态检查 | `ruff check src benchmark demo tests scripts` → All checks passed |

## 三、第一轮跑出的 8 个失败，以及它们为什么不是回归

第一次全量跑在共享库 `.dev/pgdata/aegisloop` 上（该库自 12-03 起被多次 demo、压测、矩阵共用），出现 8 个失败：

| 用例 | 断言失败 |
| --- | --- |
| `test_runner_records_provenance_for_every_run` | provenance 字段缺失 |
| `test_report_never_counts_planned_as_success` | 计划数被计入成功 |
| `test_repeat_is_aggregated_into_case_cells` | 重复未聚合进 case 单元 |
| `test_platform_failure_keeps_raw_results` | 平台失败未保留原始结果 |
| `test_second_worker_cannot_claim_a_live_lease[postgres]` | 第二个 worker 领到了活租约 |
| `test_canceled_task_is_not_claimable[postgres]` | 已取消任务仍可领取 |
| `test_worker_completes_a_claimed_attempt[postgres]` | 完成路径断言不符 |
| `test_one_hundred_concurrent_claims_yield_one_lease[postgres]` | 100 并发出现 3 个赢家（应为 1） |

排查过程：

1. 在一次性库上只跑这两个文件：`26 passed, 1 skipped`，8 个失败全部消失。
2. 在一次性库上跑全量：544 项，0 失败。
3. 检查夹具：`tests/recovery/test_attempt_queue.py` 只 `TRUNCATE tasks, task_events, task_attempts`，审批、审计、租约历史等表跨轮残留；用例里写死 `task-1` 这类 ID，撞上残留行就会出现"两个 worker 同时持有租约"的假象。
4. `docs/verification-log.md` 2026-12-04 那条也记录过同源现象（当时 4 个持久化失败在单文件复跑中未复现，判定为 `.dev/pgdata` 残留）。

结论：**不是代码回归，是测试环境不隔离。** 这也直接推出了 `docs/evidence-publishing.md` 的硬规则——对外证据只在一次性库上采集。

顺带记录一个容易踩的坑：`AEGISLOOP_DATABASE_URL` 不会让集成测试取消跳过，必须用 `AEGISLOOP_TEST_DATABASE_URL`。最初只设前者时结果是 `428 passed, 116 skipped`，那 116 个全是 PostgreSQL 用例，不是"通过"。

## 四、测评与 demo 实跑

```bash
PYTHONPATH=src:. .venv/bin/python -m benchmark.runners.execute --repeat 3
PYTHONPATH=src:. AEGISLOOP_DATABASE_URL="$URL" .venv/bin/python -m demo.run_demo
PYTHONPATH=src:. AEGISLOOP_DATABASE_URL="$URL" .venv/bin/python -m demo.external_kill
```

| 项 | 结果 | 备注 |
| --- | --- | --- |
| 确定性校准 | 96/96 完成，`success_rate=1.0`，`mean_score=1.0` | `note` 自述 `FakeModel calibration run`，只证明聚合管线 |
| 五镜头 demo | 5/5，9s | 正常 8 事件/3 模型/2 工具；恢复 8 事件无空洞、哈希一致；跨租户拒绝 2 次；幂等 `attempt_count=1`；审批 `worker_exit=3` 且无产物 |
| 外部 kill | `SIGKILL`，`killed_returncode=-9`，4 事件时中断，恢复后 8 事件，`seqs_gap_free=true`，`state_hash_matches_reference=true`，9s | 真实进程、真实租约过期 |

## 五、原始文件与指纹

| 文件 | sha256 |
| --- | --- |
| `docs/evidence/raw/pytest-544.xml` | `feb6286b9b9d1821e848c8746a31d5b46ea4b9ca3eecb31c0a7ccbcf3cefd5e2` |
| `docs/evidence/raw/bench-calibration-96.json` | `850f5e67ade175d5ada8514f19c32c09c0cbd019d1630c0aa8b1e3697a0c91f0` |
| `docs/evidence/raw/demo-five-shots.json` | `ac79b081f73d9b4644ee19bee191bcd92c3b8b7f8216d15f162442b0132ca73d` |
| `docs/evidence/raw/demo-external-kill.json` | `5afdd7c5f24676eb095d92ce9876e710d85000d815d3951f6919778d6b4f7c0f` |
| `docs/evidence/raw/matrix-live-32.json` | `f4eeba9aa76cf0d6843ff462b3633c29f1934209b16a0ee33bce3c15d98fbdb0` |
| `docs/load-two-workers.json` | `c32417c7d2a33865b5f14ccf90cf7269d3a06120d684e0cab1c5fa053f2dbeda` |

核对方式：`shasum -a 256 docs/evidence/raw/* docs/load-two-workers.json`。

## 六、本轮没做的

- 真实模型矩阵没有复跑：`matrix-live-32.json` 来自提交 `4db15c9`（2026-12-03），本轮代码是 `4599bdd`。它在站上必须标"历史运行"，不能和本轮测试混成同一批数据。
- 30 分钟 soak、31 分钟单任务 soak 未跑；已有 `docs/evidence/D10-*`、`D11-*` 的历史记录。
- 工作区有 5 个未提交改动（属另一会话在改矩阵与文档），所以本轮基线标记为"预发布"，发布前要在干净提交上重跑一次。
