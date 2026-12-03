# 真实 Agent 循环复盘（2026-12-03）

## 结论

上一轮 live 路径只发一句 goal，6/8 用例无法评分，工具链、事件溯源、state_hash 全是空的。本轮把它换成真实循环：模型 → `McpGateway`（注册表 + 权限控制 + 幂等执行器）→ 事件提交 → 按已提交事件评分。现在每个用例都能产出可复盘的事件与 state_hash。

顺带修出 8 个真 bug，其中 3 个是被真实流量直接触发的：

- 中转站 429 的「free quota」文案被当成分钟限流重试，白等 20 秒仍失败；现在直接 fail fast。
- 思考型模型的输出落在 `reasoning_content`、`content` 为空时被记成「完成但空答案」；现在回退读取。实测两个用例由 FAILED 转为 COMPLETED。
- 空 `choices` 静默产出空补全；现在抛错，不再写进结果。

## 本轮修的 bug

| # | 问题 | 修法 |
|---|------|------|
| 1 | live 只单轮、无工具、无事件 | 新增 `benchmark/runners/live_agent.py`，每例走完整循环并提交 MODEL/TOOL 事件 |
| 2 | `read_artifact` 是假 stub，任何 uri 都「成功」 | 接真实 `InMemoryArtifactStore`，找不到就报错并记为失败工具事件 |
| 3 | 模型反复调同一工具同一参数 | 记录签名，重复调用不执行，只回一句「换个动作」 |
| 4 | 无步数预算，模型不收敛 | 5 次工具调用 + 1 次收尾；预算耗尽后强制只收答案 |
| 5 | 429 每日额度当成分钟限流 | body 含 `free model quota` / `insufficient_user_quota` 时直接 `ProviderError` |
| 6 | 空响应 / 空 choices 被当成功 | `EMPTY_RESPONSE` 状态；空 choices 抛错；`reasoning_content` 回退 |
| 7 | `avg_latency_ms` 把失败样本的 None 当 0 | 只对非空延迟求均值 |
| 8 | 重跑会整份覆盖结果、额度失败混进均分 | 新增 `--merge` 按 case 合并；额度阻塞记 `score=null` 并单列 `quota_blocked` |

架构上新增的判定：`COMPLETED` / `INCOMPLETE`（没给收尾答案但已提交步骤）/ `FAILED`（额度、传输、空响应这类基础设施失败）。只有前两者参与均分，额度墙不冒充模型失败。

## 真实跑出来的数

`flint-v1.1-free` / `h1-basic-v1` / 8 例（`benchmark/results/agent-flint-v1.1-free.json`）：

- 8/8 用例都提交了事件，`scored=3`（另外 5 例撞免费额度墙）
- `completed=2 / incomplete=1 / failed=5`，`quota_blocked=5`，均分 0.4444
- 可评的 3 例：research 0.33（只检索没写报告）、structured-report 0.00（答案不是 JSON）、cross-tool-chain 1.00（读改写全链路走通）

两次实测的分界很清楚：`coding-glm-5.3-free` 与 `flint-v1.1-free` 当天额度都已耗尽，之后每次调用都在 2 个事件内 fail fast，不再假成功。完整 8 例需要额度重置后重跑，命令是 `make benchmark-agent`。

## 还没实现

- `POST /v1/benchmark-runs` 仍是 501，API 还没接上 runner。
- 前端「测试连接」直连会被 CORS 拦，缺后端 probe 端点；Benchmark 视图仍是静态快照。
- 审批是 sandbox 里自动 `APPROVED`，没有真实人工环节与恢复重放。
- 记忆、技能、审批只在本进程的内存/受控工具里跑，未接 Postgres 持久化那条路径。
- 多模型 × 多 harness 的矩阵对比、repetitions 统计还没做（`h2` 在弱模型上因严格 JSON 协议几乎全 0，这本身是待解释的现象）。
- 单例最大 5 次工具调用，不支持 30 分钟级长任务的多轮 checkpoint 续跑。
