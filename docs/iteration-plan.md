# 下一轮迭代计划：优先级与验收

日期：2026-12-03

基线：工作区 `main`，本地 PostgreSQL 16 + pgvector；起始基线 `459 passed, 1 skipped`，当前 `527 passed`。

执行进度：P0 的 M-001、O-6、B-001、DOC-002 均已完成；P1 的 O-7、K2-3、S-001、A-003、U-001 与 P2 的 O-5 已完成（`527 passed`）。

依据：[technical-plan.md](technical-plan.md) §7/§8/§10、[roadmap.md](roadmap.md)、[reference-open-go-work.md](reference-open-go-work.md)、[scale-up-assessment.md](evidence/scale-up-assessment.md)，以及当前代码复核。

## 一、结论：先做三件事



1. **把长期记忆接进执行循环**（M-001）。现在记忆只有库、门槛和测试，运行时既没有写入者，也没有召回者。

2. **把 H1/H2 从 "提示词差异" 变成 "代码差异"，并给矩阵补重复与聚合**（B-001）。矩阵计划声明了记忆、技能、Artifact 外置，执行器一项都没读。

3. **给 harness 加 digest 注册表**（O-6）。没有 digest，跑完的 96 组也无法判断是否可比。

这三项直接决定对外两句话能不能站住：**"有长期记忆隔离"和"能量化模型 × Harness"**。其余工作排在其后。

## 二、复核到的事实



| 事实               | 证据                                                                                               | 影响                                               |
| ---------------- | ------------------------------------------------------------------------------------------------ | ------------------------------------------------ |
| 测试基线全绿           | 本地 `pytest -o addopts="" -q` → `459 passed, 1 skipped`（24.18s）                                   | 可以在绿基线上做增量，不需要先修历史债                              |
| 记忆存储已实现，但零调用点    | `memory/store.py`、`infrastructure/persistence/memory.py`；`PostgresMemoryStore` 只出现在 `tests/`     | 运行时不会写记忆，也不会召回；D6 只到 "库 + 测试"                    |
| 上下文有记忆槽，但没人填     | `harness/context.py:102` 与 `:138` 接受 `memory`；`TaskRunner.__init__` 无此参数，`daemon.py:180` 未传      | 记忆对模型不可见，README 的 "长期记忆" 行口径偏乐观                  |
| 向量是 8 维占位        | `memory/store.py:12` `EMBEDDING_DIM = 8`；无 embedding provider；`0005_memory.py` 只建列未建索引           | 召回是玩具向量，不能声称语义质量                                 |
| 基准是第二套运行时        | `benchmark/runners/live_agent.py:34-44` 全用 `InMemory*`；`:156` `request_approval` 直接返回 `APPROVED` | 真实模型跑的是沙盒循环，不是生产 `TaskRunner` 的证据                |
| H1/H2 的实际差异只有提示词（第二刀已修） | 原 `build_messages` 只加完成标准与预算两句，`features` 从未被读取；现由 `features` 裁工具、走真实 `ContextBuilder`/`MemoryService`/`SkillSelector`/审批事件 | 第二刀前，矩阵声明的 `memory/skills/artifact_offload=true` 没有兑现 |
| 矩阵只有计划           | `benchmark/results/matrix-plan.json` 96 条 `PLANNED`；`/v1/benchmark-runs` 返回 501；无重复与聚合           | 无法回答 "哪个模型 / 哪套 Harness 更好"                      |
| 审批只有过期，没有升级      | `application/approvals.py:120-124`；无升级事件、无第二审批人选择                                                | 四眼审批只有 "一人 + 过期关闭"                               |
| 通知没有真实 sink      | `execution/daemon.py` 的 `_drop_after_confirm` 是空实现                                               | 回执只证明 "调用了 sink"，没有第三方送达                         |
| SSE 是数据库轮询       | `api/routes/tasks.py:73` 每 0.5s 轮询                                                               | 功能可用，推送成本与控制台实时性一般                               |
| 控制台基准页是静态快照      | `web/console.html:1708` 写死 "32/96"                                                               | 跑完真实矩阵也不会自动更新                                    |

结论：事件溯源、租约、幂等副作用、审批、RBAC、审计这条控制面已经可信；缺口集中在**能力兑现**与**评测可信度**，不是再加一套内核。

## 三、排序口径



* **宣称未闭环 > 评测可信度 > 治理缺口 > 体验与规模**。文档已经写 "已实现" 但运行时不走的能力，优先级最高。

* 外部条件不满足的一律不插队（E2B、PTC、真两机、事件触发器），沿用 [scale-up-assessment.md](evidence/scale-up-assessment.md) 的门槛。

* 动事件语义或状态机先补 ADR；只加记账事件、不进 `TaskState` 的，也要在技术方案母本留一节。

* 每项只认四件套：代码 + 用例 + `docs/evidence/<ID>.md` + `verification-log.md` 追加，再加 roadmap 状态与 README 能力行同步。

## 四、优先级总表



| 优先级 | 编号      | 事项                               | 工作量      | 依赖                    | 完成信号                                              |
| --- | ------- | -------------------------------- | -------- | --------------------- | ------------------------------------------------- |
| P0  | M-001   | 长期记忆写入、召回与重放钉版                   | 5–7 人日   | 现存储与门槛                | 跨任务召回进 prompt，重放哈希一致                              |
| P0  | O-6     | Harness digest 注册表               | 1–2 人日   | 无                     | 报告含 digest，重跑 diff 可判可比                           |
| P0  | B-001   | H2 真实化 + 矩阵重复与聚合                 | 8–10 人日  | M-001、O-6             | 每 cell 出 n / 均值 / P50/P95 / 成本；H1/H2 事件可 diff     |
| P0  | DOC-002 | 口径校准                             | 0.5 人日   | 无                     | README/roadmap 不再把 "库完成" 写成 "运行时完成"               |
| P1  | O-7     | 成本与上下文三指标                        | 2 人日     | B-001 报告 schema       | 报告含 cache\_hit/context\_occupancy/probe，缺数据为 null |
| P1  | K2-3    | 审批升级与通知 sink                     | 3–4 人日   | `authz_grants`、O-1 回执 | DONE（2026-12-03）：TTL 过半升级、过期终态、webhook 投递可追责 |
| P1  | S-001   | 审计与 OTel span 脱敏补口               | 1–2 人日   | `domain/redaction.py` | DONE（2026-12-03）：reason 与 span 属性无密钥原文           |
| P1  | A-003   | `Retry-After` 与主动 429 压测         | 1 人日     | 现有准入闸                 | DONE（2026-12-03）：429 带头，80 请求拒绝率 95%、恢复 0.057s |
| P1  | U-001   | SSE 推送与控制台补齐                     | 4–5 人日   | B-001 报告              | DONE（2026-12-03）：LISTEN/NOTIFY 唤醒；计划 / 用量 / 基准页读真实数据 |
| P2  | O-5     | 技能四分结构与三态路由                      | 2–3 人日   | 无                     | DONE（2026-12-03）：点名 / 关键词 / 常驻三通道；常驻 token 预算 400 |
| P2  | —       | 事件触发器、跨进程闸、E2B/PTC、真两机、O-8、MinIO | 各 2–8 人日 | 外部条件或新组件              | 沿用暂缓清单，条件满足再动                                     |

## 五、P0 详情

### M-001 长期记忆接线（5–7 人日）

**问题。** 记忆的写入、召回、遗忘在库里都有，但生产路径没有一个调用者；`ContextBuilder` 的 `memory` 参数是死参数。README 的 "长期记忆" 行只到存储层，D6 的 "VERIFIED" 也只覆盖生命周期测试。

**落点。** `memory/`、`infrastructure/persistence/memory.py`、`application/ports.py`、`execution/daemon.py`、`execution/runner.py`、`harness/context.py`、`api/routes/`（新增 memories 路由）。

**做法。**



1. **嵌入抽象。** 新增 `EmbeddingProvider`：真实实现走 OpenAI 兼容 `/embeddings`；测试用确定性 `hash-v1` 假嵌入。维度可配（384/768/1536），不要让 8 维占位继续冒充语义向量。迁移 `0016` 增加 `embedding_model`、`embedding_dim` 两列，按模型版本隔离旧数据；旧 8 维行不参与新召回。

2. **MemoryService。** 统一 `remember/recall/supersede/forget`，复用现有写入门槛与 prefilter（tenant/user 先在 SQL 里限定，再算距离），成为技术方案 §8.2 的第四个强制点。

3. **写入来源：控制面派生。** 模型不获得 `remember` 工具；任务终态时由控制面从已提交事件生成情节记忆（`goal + final answer`），不调模型、confidence 固定、先查 `(task, seq, kind)` 再写，避免恢复后重复写。授权仍不在模型手里。

4. **召回与钉版。** 每次模型调用前按 `goal + 最近一步` 召回，注入 `[memory]` 段；召回结果（id、内容哈希、分数）先落一条 `MEMORY_RECALLED` 事件，再提交 `PROMPT_RENDERED` 并在 payload 里引用。**重放只读事件，不重新查库**—— 否则同一前缀两次渲染哈希会不同，A2 的契约当场破。

5. **预算。** 记忆段与技能段一起计入 `max_chars`；超预算按分数截断，并在 prompt 里写明截断条数，不静默丢。

**验收。**



* `pytest tests -k "memory or prompt_render or replay"` 全绿；新增 `tests/integration/test_memory_runtime.py`。

* 跨用户、跨租户召回为空；越权写入 / 遗忘返回 403；遗忘只留无正文 tombstone。

* 同一事件前缀重放两次，`PROMPT_RENDERED.prompt_sha256` 一致，且 `state_hash`、`model_calls`、预算不变。

* 嵌入服务不可用时任务继续跑，记忆降级为空并记 `memory_unavailable`，不得阻断执行。

* `GET /v1/memories`、`DELETE /v1/memories/{id}` 可按 owner 读取与遗忘。

* demo 增第六镜头：任务 A 写偏好，任务 B 召回并体现在答案里；证据 `docs/evidence/M-001.md`。

**风险。** 真实嵌入要额度与延迟；`render_hash` 的既有断言会因为多出 `[memory]` 段而变化，必须同步 demo 与 benchmark 夹具；新增事件需 ADR-0006（记忆接线与召回钉版），并补 technical-plan 第二十七节。

### O-6 Harness digest（1–2 人日）

**问题。** 矩阵只写 `harness_version` 字符串，同一版本两次跑批的代码可能不同，报告无法判断可比性。

**做法。** `harness/` 增注册表：版本 → 代码 digest（`harness/` 目录树哈希）→ 能力声明（memory/skills/artifact/approval）。`benchmark/runners/matrix.py` 与报告写入 digest；`HARNESS_VERSION_MISMATCH` 的 fail-closed 行为保持不变。

**验收。** 未注册版本仍在 `TASK_STARTED` 前失败且不调模型（既有用例全绿）；报告含 digest；两次跑批 digest 不同则报告显式标注 "不可比"。

### B-001 H2 真实化与矩阵统计（8–10 人日，拆三刀）

> 进度：三刀均已完成。第一刀 repeat + cell 聚合 + P50/P95 + 空值口径；第二刀 H2 走真实 ContextBuilder/记忆/技能/Artifact/审批；第三刀基准复用生产 `TaskRunner`，`live_agent` 不再维护平行循环。证据见 [evidence/B-001.md](evidence/B-001.md) 与 [ADR 0007](adr/0007-single-execution-path.md)。

**问题。** 计划里 H2 声明 `memory/skills/artifact_offload=true`，执行器只改了两句提示词；`recall_memory`、`write_memory`、`request_approval` 是假 handler；整条路径用 `InMemory*`，和生产 `TaskRunner` 是两套实现。这样跑出来的 "H2 收益" 不是 Harness 的收益。

**第一刀（2 人日，已完成）：统计先成立。**



* `--repeat N`，按 `case × model × harness` 聚合成 cell：n、成功 / 不完整 / 失败、均分、P50/P95 延迟、tokens、成本、`quota_blocked` 单列。

* 保持 "额度墙不算模型失败" 的既有口径；缺数据写 `null`，不写 0。

* 产出 `benchmark/reports/matrix-report.json`，含每个 run 的 `run_id` 与原始结果路径。

**第二刀（4 人日，已完成）：H2 变成代码差异。**



* H1：同一批工具、无记忆、无技能披露、无 Artifact 外置、纯文本可接受。

* H2：真实 `ContextBuilder`（技能短名单 + 记忆注入 + 上下文裁剪）、Artifact 外置、审批挂起后用脚本化审批人批准并续跑。

* `features` 从声明变成开关；同一 case 的 H1/H2 在 `PROMPT_RENDERED` 的 tool 数、memory 摘要、skills 列表与事件类型上可直接 diff。

* 审批不再自动 `APPROVED`；基准里用脚本化审批人，但仍走 `WAITING_APPROVAL → 决策 → 续跑`。

**第三刀（4 人日，已完成）：收成一条执行路径。**



* `TaskRunner` 新增可注入 `event_store` / `attempt_queue`；benchmark 用内存端口直接构造真实 `TaskRunner`，删掉 `live_agent` 的平行循环。

* 边界由 [ADR 0007](adr/0007-single-execution-path.md) 固定：注入模式不覆盖 PostgreSQL projector/计量账本；`execute.py` 的 FakeModel 校准路径不冒充运行时证据。

**验收。**



* 确定性 fake 模型可跑 `8 case × 2 harness × 2 model × 3 repeat` 全绿，不耗额度，证明聚合与开关正确。

* 真实模型至少完成 1 组 8 case（额度允许时补全 96 组）；报告按 cell 给出 n、均值、P50/P95、成本、失败分类。

* 每个 run 保留 `PROMPT_RENDERED`、`state_hash`、事件序列、harness digest、requested/resolved model。

* 证据 `docs/evidence/B-001.md`；README 的 "96 组仍只是计划" 改成真实进度。

**风险。** 中转站免费额度是硬约束；`TaskRunner` 与 Postgres 绑定较深，端口化可能牵连 6 个以上测试；30 分钟长任务不进矩阵，避免把短用例结论外推。

### DOC-002 口径校准（0.5 人日）

把 README 与 roadmap 的失真改掉：记忆行改为 “存储 + 运行时已接线，默认词法嵌入”；基准行明确 “H1/H2 当前只有提示词差异，记忆 / 技能 / Artifact 未接线”；96 组标注 “计划，未执行”。M-001/O-6 合入后已按新口径更新；H2 的真实能力等 B-001 完成后再改。这一条不产生功能，只避免用文档冒充能力。

## 六、P1 摘要



* **O-7 成本三指标（已完成）。** `cache_hit_rate`、`context_occupancy`（`prompt_chars / 窗口`）、单条探活；报告缺数据为 `null`。这是 "同分不同成本" 的归因依据，排在 B-001 之后做，直接吃它的报告 schema。

* **K2-3 审批升级与通知（已完成，2026-12-03）。** TTL 过半发 `APPROVAL_ESCALATED`，从 `authz_grants` 选第二审批人；到期走既有 `FAILED` + `failure.code=APPROVAL_EXPIRED`，不新增第六个任务状态；通知复用 outbox + O-1 回执投到可配置 webhook，未配 sink 时消息保持 pending 并记失败回执。证据 `docs/evidence/K2-3.md`。

* **S-001 审计与 span 脱敏（已完成，2026-12-03）。** 复用 `domain/redaction.py` 对 `audit_log.reason` 与 OTel span 属性做同一套清洗；审计在算哈希前清洗，span 属性统一走 `set_redacted_attribute`；补注入密钥用例。证据 `docs/evidence/S-001.md`。

* **A-003 准入响应头（已完成，2026-12-03）。** 429 加 `Retry-After` 与结构化 body；新增 `scripts/load_admission.py` 在隔离库主动压满闸，80 请求 / 4 准入 / 76 拒绝（95%），取消后 0.057 秒恢复；跨进程全局闸仍不做。证据 `docs/evidence/A-003.md`。

* **U-001 推送与控制台（已完成，2026-12-03）。** SSE 改为事件提交后唤醒，PostgreSQL 走 `LISTEN/NOTIFY` 触发器、无 listener 回退 0.5 秒轮询；控制台计划、用量、基准页读真实 API，任务页用 Bearer + `ReadableStream` 渲染 SSE；`/v1/benchmark-runs` 只读 `benchmark/reports` 真实报告，`POST` 仍 501。证据 `docs/evidence/U-001.md`。

* **O-5 技能三态路由（已完成，2026-12-03）。** `#id` 点名必选、`keyword` BM25、`always_on` 常驻三通道；常驻按正文估算受 400 token 预算限制，未知点名失败；BM25 仍是默认，checksum 钉版不变。证据 `docs/evidence/O-005.md`。

## 七、暂缓项与反转条件



| 项                       | 现在不做的理由                                                   | 什么条件下再启动               |
| ----------------------- | --------------------------------------------------------- | ---------------------- |
| 事件触发器                   | 需要 "游标 + 幂等键 + 去重表" 才能 exactly-once；cron/interval 已覆盖定时场景 | 有跨任务事件驱动需求，且能接受 2–3 人日 |
| 跨进程全局模型 / 工具闸           | 需要新组件；进程内信号量是既定边界                                         | 单机多 worker 出现模型并发打爆    |
| E2B `ExecutionProvider` | 无密钥 / 配额，且要先有 provider 协议与能力协商                            | 有真实密钥，且本地 provider 先跑通 |
| PTC                     | 没有沙箱就执行模型代码，等于把 RCE 塞进 worker                             | E2B 或等价沙箱可用之后          |
| 真两机三 Worker             | 只有一台主机，无法做网络分区与时钟偏移                                       | 有第二台主机 / VM            |
| O-8 CLI provider        | 中间状态不可重放，只能整体记账                                           | 需要 "执行后端对照" 实验         |
| 并行工具                    | 与事件溯源的单写序列冲突，需先定合并语义                                      | 串行基线稳定后再评估 DAG         |
| MinIO / Docker          | 本地目录桩已够用，属可选环境                                            | 需要真实对象存储语义或对外部署        |

## 八、建议节奏



| 周     | 内容                                    | 出口                    |
| ----- | ------------------------------------- | --------------------- |
| 第 1 周 | DOC-002；M-001 的嵌入抽象、MemoryService、API | 记忆可写可读，单测绿            |
| 第 2 周 | M-001 召回注入、重放钉版、写入来源与隔离用例；O-6         | 跨任务召回演示 + prompt 哈希一致 |
| 第 3 周 | B-001 三刀                               | 聚合报告 + H1/H2 事件可 diff + 单一 `TaskRunner` 路径 |
| 第 4 周 | B-001 第三刀 + 真实模型冒烟                    | 一条执行路径 + 一组 8 case 真跑 |
| 第 5 周 | K2-3、S-001、A-003                      | 审批升级可追责，审计无密钥原文       |
| 第 6 周 | U-001、O-7、O-5                         | 控制台读真实数据，成本维度进报告      |

如果只有一周：**只做 M-001 + O-6**。记忆是当前最大的一处 "文档已写、运行时不走"，digest 是后续所有基准结论的前提。

## 九、交付纪律



* 每项先写失败用例，再写最小实现；没有可复跑输出不得标 DONE。

* 新事件不改 `TaskState`；改语义先 ADR。

* 不在本仓引入第二套队列、状态机或发布订阅总线。

* 不复制 `open-go-work` 代码；只吸收行为与设计。

* 每项完成同步五处：代码、测试、`docs/evidence/<ID>.md`、`verification-log.md`、`roadmap.md` 与 README 能力行。