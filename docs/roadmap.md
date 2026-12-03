# Roadmap

详细执行步骤、验证命令和证据要求见 [execution-playbook.md](execution-playbook.md)；真实结果见 [verification-log.md](verification-log.md)。

| 阶段 | 交付 | 状态 | 下一步 / 阻塞 |
| --- | --- | --- | --- |
| E0 | Python、PostgreSQL、干净基线 | IN_PROGRESS | 环境 READY，真实迁移与自检通过；Docker/MinIO 未配置（可选）；模型走 OpenAI 兼容中转，免费额度有限 |
| D1 | 领域模型、PostgreSQL Repository/EventStore、迁移 | VERIFIED | 契约测试双后端通过；进入 D2 队列与租约 |
| D2 | 队列、Worker、租约、fencing、取消 | VERIFIED | 两进程竞争与迟交被拒已验证；进入 D3 |
| D3 | Agent、Reducer、Checkpoint、Artifact | VERIFIED | 重放一致性已验证；进入 D4 工具幂等 |
| D4 | 工具幂等、副作用恢复、Outbox | VERIFIED | 幂等与对账已验证；进入 D5 MCP 与 Skills |
| D5 | MCP、Skills、权限前过滤 | VERIFIED | 注册表与按需加载已验证；进入 D6 记忆 |
| D6 | 长期记忆与遗忘 | VERIFIED（存储 + 运行时 M-001） | pgvector 预过滤、召回钉版与情节记忆写入已验证；语义嵌入需 `openai` 模式 |
| D7 | OIDC、ABAC、审批与审计 | VERIFIED | 生产身份、四眼审批、审计已验证；进入 D8 |
| D8 | Provider、Harness、报告与溯源 | VERIFIED | 132 组确定性校准完成；真实模型 32 组 `core-v2` + 12 组 `core-v3` 复合压力完成；`core-v4` 两个模型能力 case 已接、真实首轮待充值 |
| D9 | 通用端到端演示 | VERIFIED | 五镜头可复跑，恢复哈希一致；进入 D10 |
| D10 | 30min+ 长稳与发布门禁 | VERIFIED | 30 分钟长稳 0 失败；外部 SIGKILL 恢复通过；公开扫描 0 命中；clone 复跑通过；发布 v0.1.0 |

| D11–D12 | P0 加固：任务终态、租约生命周期、预算、常驻运行时、单任务 30min | VERIFIED | P0-4 实测 1880.9s、28 事件无缺口、SUCCEEDED、15000 tokens=25×600；P0 阶段完成，可冻结版本 |

## 内核校准（K1–K3）

设计依据见 [runtime-kernel-redesign.md](runtime-kernel-redesign.md)，技术方案见 [technical-plan.md](technical-plan.md) 第十三节。目标是把"五条能力"补成"五纵三横"，先让 runtime 可托管，再谈多机与规模化。

| 阶段 | 交付 | 状态 | 下一步 |
| --- | --- | --- | --- |
| K1 | KernelContext、租户与配额准入、同事务计量、usage ledger、审计哈希链与 verify API | DONE（K1-001） | 策略包与风险分级进入 K2 |
| K2 | PolicyBundle 与风险分级、审批升级、cron/event 触发器、priority/run_at、租户公平性、取消传播 | IN_PROGRESS（K2-001 策略包与审批；K2-002 调度与触发器；K2-3 审批升级与 webhook 通知已完成） | 事件触发器按 [规模化评估](evidence/scale-up-assessment.md) 暂缓 |
| K3 | step 级 span、metrics、trace↔benchmark 关联、远程 MCP transport、多进程压测 | DONE（K3-001 可观测；K3-002 远程 MCP；K3-003 本地两进程模拟） | 真两机三 Worker、故障注入与持续压测需第二台主机，见 [规模化评估](evidence/scale-up-assessment.md) |
| L2 | Harness 接线：Planner、ContextBuilder、ToolDispatcher、Observer、Terminator | DONE（L2-001；审批分支由 K2-001 补齐，Observer 留 K3） | 记忆注入已由 M-001 完成 |

## 生态吸收（A1）

设计依据见 [adr/0003-ecosystem-adoption.md](adr/0003-ecosystem-adoption.md)。判定标准是三条不变量——可重建、授权不在模型手里、失败可审计——不是能力多少。本阶段只做 P0 三项，均不改动事件语义。

| 阶段 | 交付 | 状态 | 下一步 |
| --- | --- | --- | --- |
| A1 | 类型化文件工具、准入背压、BM25 skill 选择与选择事件 | DONE（A1-001～A1-003） | P1 评估项，动工前补 ADR |

> 新增第三参照（数字员工平台 open-go-work）的吸收清单见 [reference-open-go-work.md](reference-open-go-work.md)：O-1～O-4 为 P0，O-5～O-7 为 P1，O-8 仅作可选 provider；每项自带落点与验收，按清单顺序动工，不改变 A1 的三条不变量。落地进度见下表。

## open-go-work 吸收（O）

| 阶段 | 交付 | 状态 | 下一步 |
| --- | --- | --- | --- |
| O-3 | 事件 payload 落账前脱敏与截断 | DONE（O-003，2026-12-03） | 证据 `evidence/O-003.md` |
| O-1 | 投递回执作为一等事件 | DONE（O-001，2026-12-03） | 证据 `evidence/O-001.md`；回执查询 API 未做 |
| O-4 | 工作区三流目录约定 | DONE（O-004，2026-12-03） | 证据 `evidence/O-004.md` |
| O-2 | 计划级审批对象 | DONE（O-002，2026-12-03） | 证据 `evidence/O-002.md`；热审批 110s 预设未做 |
| O-6 | Harness digest 注册表 | DONE（O-006，2026-12-03） | 证据 `evidence/O-006.md`；矩阵计划与报告均带 digest |
| M-001 | 长期记忆运行时接线：召回、钉版、终态写入、API | DONE（M-001，2026-12-03） | 证据 `evidence/M-001.md`；默认词法嵌入，语义模式待真实密钥 |

### A1-001 类型化文件工具（DONE）

落点 `src/aegisloop/infrastructure/tools/files.py`，注册到现有 `runtime` 本地 MCP server，复用 `tools/list`、`tools/call` 与 checksum 钉版本路径。证据见 `evidence/A1-001.md`。

验收：

- 路径必须落在配置的根内：先 `Path.resolve()` 再 `is_relative_to(root)`；越界与 symlink 逃逸统一返回 `{"error": "path_out_of_root"}`。
- 单文件上限 `file_tool_max_bytes`（默认 1 MiB），超限拒绝，不截断。
- 写类工具（`write_file`、`patch`）走现有 `policy_approval_risk`，高风险进 `WAITING_APPROVAL`。
- `search_files` 返回 `路径:行号:内容`，结果只经 `TOOL_RESULT_COMMITTED` 回填。

验证：`pytest tests -k "file_tools or local_mcp"`；手工用例覆盖 `../../etc/passwd`、指向根外的 symlink、2 MiB 文件、无 scope 调用写工具。

### A1-002 准入与背压（DONE）

落点 `src/aegisloop/application/tasks.py`、`src/aegisloop/core/config.py`、`src/aegisloop/execution/runner.py` 与 `src/aegisloop/execution/queue_depth.py`。现有 `SKIP LOCKED` 认领与租户 `max_concurrent_tasks` 不变，只在其上加闸。

验收：

- 新增 `worker_max_inflight`、`model_concurrency`、`tool_concurrency`，默认值必须保持当前基线行为不变。
- 超限时创建接口返回 429 `queue_saturated`，计入 metrics，不得阻塞请求。
- 新增 `aegisloop_queue_depth`（按 tenant 与状态）。
- 工具并发上限独立于 worker 数：一个慢工具不得占满池。

验证：`pytest tests -k "pool or admission"`；用 `docs/load-two-workers.json` 做前后对比，吞吐、排队延迟、认领分布入库。

结果（2026-12-03）：新增 `QueueSaturated` 与 `TaskService(max_inflight)`；PostgreSQL 准入用 `pg_advisory_xact_lock` 串行化，两个并发创建只允许一个成功。API 返回 429 并计入 `aegisloop.admission.rejections`；daemon 为模型/工具各建一个进程内 `asyncio.Semaphore`；`QueueDepthMonitor` 每 15 秒按租户/状态写 `aegisloop.queue.depth`。新增 7 项用例，全量 `311 passed, 1 skipped`（原 304）。前后压测：run `e5ef4212` 40/40、70.7 任务/秒、p50 182.8ms、认领 19/21，相对 run `759b4a35` 无退化。证据见 `evidence/A1-002.md`。跨进程全局模型/工具闸、`Retry-After`、按租户公平准入与主动 429 压测未做。

### A1-003 BM25 选择与选择事件（DONE）

落点 `src/aegisloop/skills/loader.py::SkillSelector`；`harness/context.py` 不改判定逻辑，只消费短名单。

验收：

- BM25 替换现有关键词交集，同输入排序确定，同分按 `id` 稳定排序。
- 新增 `skill_selected` 事件：`skill_id`、`version`、`score`、`reason`、`ranker`；未命中不写事件，注入一条“本回合无匹配 skill”的说明。
- 外部 reranker（JEV/TypeSafe）只以 flag 打开：3 秒超时、无重试、失败回退 BM25 并记冷却，密钥缺失直接跳过。
- 短名单携带 `sha256` 校验后的 manifest，加载仍走 `SkillLoader.load`。

验证：`pytest tests -k skills`；固定 roster 快照 + 20 条查询的排序基线，落进 benchmark fixtures。

结果（2026-12-03）：`skills/bm25.py` 用英文词（过滤停用词）与中文二元组计算 BM25，排序 `(-score, id)`；`SkillSelector.select` 返回带 `checksum`/`score`/`reason`/`ranker` 的短名单。Runner 在首个模型调用前选一次并提交 `SKILL_SELECTED`，reducer 累积 `selected_skills`，重放不重选；未命中写 `[skills] 本回合无匹配 skill`。`SKILL_ROSTER_PATH` 支持可选 `instructions`，全部条目都带正文时启动阶段校验 sha256 并用 `SkillLoader` 注入；外部 reranker 仅 flag 打开，3 秒超时、失败回退 BM25 并冷却 60 秒。新增 20 项用例与 `benchmark/cases/skill-selection.json`（8 skill / 20 query，含 2 负例），全量 `331 passed, 1 skipped`（原 311）。证据见 `evidence/A1-003.md`。未做向量召回、中文分词器、技能市场/热更新、具体厂商 reranker 对接与真实模型质量评估。

## 输入侧补全（A2）

依据 [ADR 0003](adr/0003-ecosystem-adoption.md) 的第①条不变量：目前“可重建”只覆盖了输出侧——模型返回什么进了事件流，模型看到什么没有。Temporal 的做法是把 prompt 钉在 Activity 的历史里；对应到本项目，就是让渲染后的字节也进事件流。A2 两项都不改控制面语义，也不新增队列或存储。

技术方案见 [technical-plan 第二十三、二十四节](technical-plan.md)，本节只保留执行摘要与验收要点。两项的交付定义一致：代码 + 用例 + `docs/evidence/A2-00x.md` + `verification-log.md` 追加 + 本表状态改 DONE，缺一项不算完成。

| 阶段 | 交付 | 状态 | 下一步 |
| --- | --- | --- | --- |
| A2 | PROMPT_RENDERED 事件、harness 版本 fail-closed | DONE | 已完成 |

### A2-001 渲染输入落事件（DONE）

落点 `execution/runner.py` 的 `_request`/模型调用点（live 路径）、`harness/context.py`（返回 `omitted_steps` 与 `render_hash`）；`execution/loop.py` 只被测试使用，同步改或显式标注不纳入 A2 均可，但不得两套语义并存。

关键约束（细节见 §23）：

- 事件在 `model.invoke` **之前**提交，且 `PROMPT_RENDERED` 不得进入 `TaskState`；`state_hash`、`model_calls`、预算与步数上限都不变，否则 D9/D10 参考哈希作废。
- 正文默认外置 Artifact，事件只留 `artifact_uri` 与 `prompt_sha256`；`PROMPT_RENDER_MODE=hash` 时不留正文。
- `omitted_steps` 与 prompt 内的省略提示同源。
- 既有断言要同步：`demo` 五镜头的 `event_seqs` 与“每任务 2 模型 + 1 工具”计数会变，属预期变更，`docs/demo.md`、第十二节与 benchmark 夹具一并更新。

验收（字段定义以 §23.2 表为准）：

- 每次模型调用前有且只有一条 `PROMPT_RENDERED`，字段至少含 `prompt_sha256`、`prompt_chars`、`omitted_steps`、`tools_fingerprint`、`tool_count`、`skills`、`harness_version`、`model`、`step_seq`、`prompt_body`。
- **不进入 `TaskState`**：`state_hash`、`model_calls`、预算与步数上限均不变；重放不得把它当进度。
- 同一事件前缀 + 同一 `ContextBuilder` 重建出的 messages，规范化哈希必须等于 `prompt_sha256`；不等即回归。
- `omitted_steps` 与写进 prompt 的“omitted N”同源，不得出现“事件说丢 3 条、prompt 说丢 5 条”。

验证：`pytest tests -k "prompt_render or replay or state_hash"`；新增断言——“同一状态渲染两次哈希相同”“外置 Artifact 读回字节一致”。

### A2-002 harness 版本 fail-closed（DONE）

落点 `execution/runner.py`（`_load` 之后、任何状态提交之前）、`domain/errors.py`、`application/replay.py`。细节见 §24。

验收：

- 新增 `HarnessVersionMismatch`（`code=HARNESS_VERSION_MISMATCH`），**必须在 `TASK_STARTED` 之前**判定，否则会留下“已开始”的假记录。
- 配置项 `REGISTERED_HARNESS_VERSIONS`（Settings 字段 `registered_harness_versions`，默认 `h1-basic-v1`）；空值视为配置错误，启动即失败。
- 不匹配时写 `TASK_FAILED`，`failure` 附 `pinned` / `registered` 两份清单；不调模型、不派发工具、不消耗预算、`model_calls` 保持原值。
- checkpoint 版本不一致的现有行为（丢弃 checkpoint、回退全量重放）保留，两件事互不替代；同一时刻只允许一个注册版本可执行。
- 已有基线的 32 组确定性矩阵必须仍全绿，不得靠“重跑基准”掩盖。

验证：`pytest tests -k "version or replay"`；手工用例：把某任务的 `harness_version` 改为 `h0-legacy` 再恢复，应得 `TASK_FAILED` + `HARNESS_VERSION_MISMATCH`，且事件里没有 `TASK_STARTED`。

### 观察项：事件历史分段（Continue-as-New 对应）

不进任务表。触发条件：`events_per_task` 的 P95 > 512 条，或单任务事件字节 > 8 MB（指标 `aegisloop.events.per_task`、`aegisloop.events.bytes`，先只观测不告警）。届时方案固定为“**新段 + 血缘**”：同一 `task_id` 起新 segment，旧段只读，用 `segment_id` 与 `parent_segment_id` 连接。**禁止原地改写或压缩已提交事件**——append-only 是审计链的地基。

### P1 生态吸收与评估

RBAC-lite（`security/authz.py` 的 PDP 与 `AUTHZ_DECISION` 事件）已完成角色矩阵、五类判定点、shadow 审计、角色继承、租户动态授权、OIDC group 映射与角色目录；本轮补齐持久化 `authz_grants` 表与角色 CRUD（[P1-RBAC 证据](evidence/P1-RBAC.md)，[持久化证据](evidence/P1-RBAC-PERSISTENCE.md)）。DeepEval 评分器已落地 `benchmark/graders/`：20 case fixture、固定 judge 版本、graders 三态与 checksum（[P1-DEEPEVAL 证据](evidence/P1-DEEPEVAL.md)）。E2B `ExecutionProvider` 与 PTC harness 变体仍在 ADR 0003 的条件采纳清单内，评估结论与前置门槛见 [规模化评估](evidence/scale-up-assessment.md)：暂缓，不以无沙箱的 stub 冒充完成。

当前基线：Python 3.12.14，嵌入式 PostgreSQL 16.2 + pgvector 0.6.2，迁移链 `0001`–`0018`；Ruff 通过；真实 PostgreSQL 上 `552 passed, 1 skipped`（跳过项是内存后端并发用例）；CI 使用 pgvector 服务跑同一套集成测试；132 组矩阵已用确定性 FakeModel 全量跑通并按 cell 聚合；真实模型付费通道已因余额耗尽暂停，`core-v2` 完成 32 组首轮（H2 均 1.0，H1 0.4479 / 0.4062），`core-v3` 复合 case 完成 12 run（H2 均 1.0，H1 均 0.1667）；`core-v4` 两个模型能力 case 已接 runner/评分，真实首轮待充值；H2 仍触顶，完整 132 组未执行。

## 下一轮迭代（进行中）

详细拆解、工作量与验收见 [iteration-plan.md](iteration-plan.md)。判断是控制面已可信，缺口集中在“能力兑现”与“评测可信度”：记忆已接入运行时；H2 已由 `features` 驱动真实上下文、记忆召回、技能选择、Artifact 外置与审批挂起；基准已复用生产 `TaskRunner`，不再维护平行循环。

| 优先级 | 编号 | 事项 | 状态 |
| --- | --- | --- | --- |
| P0 | DOC-002 | README/roadmap 口径校准（记忆、H1/H2、96 组） | DONE（随 M-001 同步） |
| P0 | M-001 | 长期记忆写入、召回、重放钉版与隔离 | DONE（2026-12-03） |
| P0 | O-6 | Harness digest 注册表 | DONE（2026-12-03） |
| P0 | B-001 | H2 真实化、矩阵重复与聚合、单一路径 | DONE（三刀完成，ADR 0007） |
| P1/P2 | O-7 / K2-3 / S-001 / A-003 / U-001 / O-5 | 成本维度、审批升级与通知、审计脱敏、`Retry-After`、推送与控制台、技能三态路由 | DONE（2026-12-03，证据 U-001 / O-005） |

P2 暂缓项不变：事件触发器、跨进程全局闸、E2B/PTC、真两机三 Worker、O-8、MinIO/Docker；反转条件见 [scale-up-assessment.md](evidence/scale-up-assessment.md)。
