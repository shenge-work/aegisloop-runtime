# 参照评估：open-go-work 吸收清单

- 状态：O-1 / O-2 / O-3 / O-4 / O-5 / O-6 / O-7 已完成（2026-12-03）；O-8 待落地
- 日期：2026-12-03
- 参照对象：`nodetime/open-go-work`（本地快照 `~/Documents/open-go-work`）
- 采集方式：`github.com:443` 在本机不可达，改由 `codeload.github.com` 下载快照后本地 `git init`，`origin` 已指向原地址但**无上游历史**；如需完整历史，网络通畅后 `git fetch origin` 补齐。
- 与 [ADR-0003](adr/0003-ecosystem-adoption.md) 的关系：它记录了 Hermes（Agent 当产品）与 dsh（harness 当产品）两个参照极；本文补第三极——**把 Agent 当员工、把 IM 当入口的产品化路线**。所有条目同样按三条不变量过滤（可重建、授权不在模型手里、失败可审计）。

## 一、参照对象是什么

不是 Agent Runtime，而是一套「数字员工」产品外壳：

| 维度 | 事实 |
| --- | --- |
| 后端规模 | FastAPI，`apps/server/src` 共 15,242 行 Python，86 个测试文件、721 个测试，轻量 DDD 四层 + AST 契约测试锁分层 |
| 执行核心 | **Claude Code CLI 子进程池**：stdin 流式多轮、`--resume` 续会话、`--session-id` 平台派生、空闲 TTL + LRU 挤出 |
| 存储 | SQLite（SQLAlchemy 2.0 + Alembic 10 个迁移），表为 `contact / project / chat_session / model_config / message_delivery / message_record / skill_pack / project_pack / plan_request / turn_event / schedule_*` |
| 通道 | 微信 iLink（`weixin-ilink>=0.3.5`）+ React Web 控制台双通道同源 |
| 模型 | 可选 LiteLLM 网关（`--extra gateway`），未装则 CC 直连降级 |
| 鉴权 | 单租户：`X-Admin-Key`，未设置时仅放行本机回环 |
| 长期记忆 | **无**。源码注释原文：「转录是 CC 唯一长期记忆，截它=真失忆」（`rewind_service.py`） |
| Benchmark | **无**。全仓 `benchmark` 零命中，只有 token 用量统计与模型探活 |
| 租户隔离 | **无**。全仓 `tenant` 零命中；项目是工作区，不是租户 |
| 许可证 | 自定义「商用授权协议（Source-Available）」，见第三节 |

架构上是「CC 负责思考与动手，平台负责入口、工作区、审批、账本」的分工：IM 和网页聊同一个员工，项目工作区用三流目录（`uploads/` 只读输入、`deliver/` 交付物、`tmp/` 草稿、`repos/` 仓库），`/plan` 先出方案再按钮批准，每轮的思考/工具调用/步骤落 `turn_event` 表供前端实时上屏。

## 二、为什么不直接改它交作业

三条结论，供后续会话避免重复论证：

1. **五问里三项要自建。** 长期记忆、多租户权限隔离、benchmark 在它仓里都不存在；中断恢复只有 CC 会话级 `--resume` 与消息回滚，没有租约、fencing、checkpoint 与重放。
2. **Harness 不在自己手里。** 作业要求「量化不同模型及 Harness 的效果」，而它的 harness 就是 Anthropic 的 Claude Code，既改不动也剥离不出自变量——基准矩阵里「Harness A vs B」这一行在它的架构里没有可用变量。这一点比能力缺口更致命。
3. **许可证不允许把衍生作品再分发。** 见下节。

结论：**不改它，只吸收设计**。参照思路不复制代码，不受再分发限制。

## 三、许可证约束（落地前必读）

`LICENSE` 为「open-go-work 商用授权协议（Custom Source-Available License）」：

- 非商业使用（个人学习、研究、教学、技术评估、非营利的内部实验）可**运行、研究、修改**；
- 衍生作品须**保留协议全文与原版权声明**；
- **不得再许可、再分发**；第四条：「未经商业授权，不得以任何渠道向第三方分发、出售、托管本软件或其衍生作品」；
- 任何商业使用需同时取得书面授权协议与权利人邮件确认，二者缺一即未授权。

对本仓的硬性要求：

- **不得复制其任何代码片段**（含改名、改注释、改语言后的复制），本仓是 MIT 且公开发布，两者许可不兼容；
- 本文及后续文档只描述**行为与设计意图**，不贴其源码；
- 引用需注明来源为 `nodetime/open-go-work` 的设计观察，不声称代码来源；
- 若后续确需引用其实现，只能作为本地私有参照，且不得进入公开仓库。

## 四、作业五问对照（写报告可直接引用的素材）

| 作业要求 | open-go-work | AegisLoop 现状 |
| --- | --- | --- |
| 30 分钟以上复杂任务 | 靠 CC CLI 兜住，代码按 4h 任务设计（stderr 缓冲上限 256KB）；会话池常驻免冷启动 | 运行时自持：租约 + 心跳 + 常驻 WorkerPool，30 分钟长稳 3050 任务 0 失败 |
| MCP / Skills | **强项**：MCP 注册表 + 连接器探测 + 审批桥；技能包四分结构 + hooks + 三态路由 | 本地/远端 JSON-RPC MCP 统一治理，BM25 短名单 + checksum 钉版 + 按需注入 |
| 长期记忆 | 无，转录即记忆 | pgvector 预过滤召回、冲突更新、遗忘墓碑、tenant 隔离 |
| 任务中断恢复 | 仅会话 `--resume` + 消息回滚（文本锚定、自动备份） | 事件溯源 + Reducer + Checkpoint；外部 SIGKILL 后续跑有证据 |
| 用户权限隔离 | 无；单 `Admin-Key` + 回环兜底 | JWT + tenant 映射 + 所有权 + 四眼审批 + 只追加审计哈希链 |
| 量化模型×Harness | 无 | 96 组矩阵计划 + 确定性执行器 + 评分器 + 溯源报告 |

**写报告时的两段可用论点：**

- 「为什么不能把执行委托给成熟 CLI」：委托换来了开箱能力，代价是中间状态不在自己账本里——恢复只能靠对方会话、授权边界只能靠对方权限模式、harness 效果无法归因。三条不变量里当场破两条。
- 「消息流水 ≠ 事件溯源」：它用 `message_record`（每条消息入站一行、出站一行、`in_reply_to` 关联）+ `turn_event`（逐轮过程）记账，业务侧够用，但缺少重放语义、尝试（attempt）分离与租约归属，崩溃后无法判定「这一步到底提交了没有」。这正是本仓把事件当唯一事实来源的理由。

## 五、吸收清单

优先级定义：P0 = 低成本且直接强化作业评分点；P1 = 值得做，需先补设计；P2 = 只作可选适配器，不进内核。工作量以人日粗估。

### O-1 投递回执作为一等事件（P0，1–2 人日）

- **状态**：DONE（2026-12-03，证据 [evidence/O-001.md](evidence/O-001.md)）。
- **它怎么做**：`message_delivery` 表给每条出站消息记送达时刻与状态（已送达 / 投递失败），与 `message_record` 通过 `in_reply_to` 外键闭环，形成双向审计。
- **为什么吸收**：本仓有 outbox 与审计链，但「交付物有没有真的送到用户/下游」不是事件，长任务的外向通知（IM、webhook）失败后无法追责，也进不了哈希链。
- **落点**：`application/outbox.py`、`infrastructure/persistence/outbox.py`；新增 `DELIVERY_ATTEMPTED` / `DELIVERY_FAILED` 事件类型进 `domain/enums.py` 与 reducer 分类（不改 `TaskState`）。
- **验收**：投递失败可重试且每次尝试落事件；审计 verify 能覆盖投递链；`pytest tests -k outbox or delivery` 通过；证据落 `docs/evidence/O-001.md`。

### O-2 计划级审批对象（P0，2–3 人日）

- **状态**：DONE（2026-12-03，证据 [evidence/O-002.md](evidence/O-002.md)）。
- **它怎么做**：`plan_request` 是独立对象——出方案 → 按钮批准（HTTP）→ 后台执行 → 结果回填 `result`，Web 轮询终态；另有「热审批」把执行中的权限请求/计划/提问实时递到审批卡，**110 秒无人应答自动拒绝**，超时或拒绝则降级为两段式挂起。
- **为什么吸收**：本仓审批是**工具级**（策略风险 → `WAITING_APPROVAL` → 批准后按批准动作续跑），缺少**计划级**对象：用户批准的是「要做哪几件事」，不是「允许调这个工具」。两层审批同时存在才像企业级。
- **落点**：`domain/approval.py`、`application/approvals.py`、`execution/approval_sweeper.py`、`api/routes/approvals.py`；`PlanProposal` 走事件（`PLAN_PROPOSED` / `PLAN_APPROVED` / `PLAN_REJECTED`），批准后由控制面派发 attempt。
- **验收**：计划对象可创建、查询、批准、拒绝，拒绝进终态；批准→派发链路有集成测试；审批超时策略可配置（默认沿用现有 sweeper 值，110s 作为可选预设）；证据落 `docs/evidence/O-002.md`。

### O-3 事件 payload 落账前脱敏与截断（P0，1 人日）

- **状态**：DONE（2026-12-03，证据 [evidence/O-003.md](evidence/O-003.md)）。落点为新增的 `domain/redaction.py`，在 `PostgresEventStore.append` / `InMemoryEventStore.append` 构造事件前清洗，写入方、状态机与重放读回同一份 payload；上限 `EVENT_PAYLOAD_MAX_BYTES` 默认 262144、最小 1024，超限按最长字符串叶子截断并留标记。规则 9 类、幂等；新增 24 项用例，全量 `370 passed, 1 skipped`。未含审计表与 OTel span 属性。
- **它怎么做**：`claude_runner.py` 落账前跑一组密钥正则（`sk-*`、`Bearer *`、各 `*_API_KEY=`、OSS AK/SK），命中替换为 `***REDACTED***`；单条 payload 上限 256KB，超限截头并加「原文 N 字符」标记。
- **为什么吸收**：本仓事件是**唯一事实来源且无保留期**，一旦工具输出把密钥写进事件，就是永久泄露面；审计链越完整，这个风险越大。
- **落点**：事件写入路径（`infrastructure/persistence/postgres.py` 与内存实现共用一层）、`observability/telemetry.py` 的 span 属性；上限走 `core/config.py` 可配。
- **验收**：注入 `sk-xxxx`、`Bearer yyyy`、`XXX_API_KEY=...` 后落库内容为 REDACTED；超限 payload 被截断且可识别；证据落 `docs/evidence/O-003.md`。

### O-4 工作区三流目录约定（P0，1 人日）

- **状态**：DONE（2026-12-03，证据 [evidence/O-004.md](evidence/O-004.md)）。
- **它怎么做**：每个项目工作区固定四目录——`uploads/`（只读输入）、`deliver/`（交付物）、`tmp/`（草稿）、`repos/`（代码仓库），由 `project_layout` 统一创建，项目级 hooks 挂在目录语义上。
- **为什么吸收**：本仓类型化文件工具已有根目录约束，但根内没有语义分区；有了分区，审计能一眼判断「这是用户给的输入还是模型写出的交付」，恢复时也能按语义裁剪。
- **落点**：`infrastructure/tools/files.py` 的根解析加子目录白名单，`read_file/search_files` 默认限定 `uploads`（只读）、`write_file/patch` 限定 `deliver` 与 `tmp`；`demo/` 脚本按新布局准备素材。
- **验收**：跨分区读写被拒且返回明确错误码；既有越界/symlink/大小用例全绿；证据落 `docs/evidence/O-004.md`。

### O-5 技能包四分结构 + hooks + 三态路由（P1，2–3 人日）

- **它怎么做**：技能资产分四类——技能（知识/流程）、指令（斜杠命令）、专家（人格与专长）、连接器（MCP），外加 hooks 挂载点；路由三态：`#包名` 点名优先 > 关键词匹配 > `always_on` 常驻随行。
- **为什么吸收**：本仓 skill 只有「BM25 选出短名单 → checksum 钉版 → 按需注入」一条路径，缺少「用户点名必选」「常驻必须注入」「斜杠指令」这三种确定性通道。企业级技能治理需要确定性与概率两条腿。
- **落点**：`skills/manifest.py` 增 `kind` 与 `routing` 字段（`pinned | keyword | always_on`）、`skills/roster.py` 增三种通道、`skills/bm25.py` 只对 `keyword` 类计分；`skill_selected` 事件补 `channel` 字段。
- **不变量约束**：checksum 钉版与「正文经 loader 按 checksum 注入」不得改动；BM25 仍是默认路径，不是唯一路径。
- **验收**：三类路由各自用例；`always_on` 有 token 预算上限并计入上下文占用；点名不存在的包返回明确错误；证据落 `docs/evidence/O-005.md`。

### O-6 Harness 版本管理面（P1，2 人日）

- **它怎么做**：CC 运行时支持版本探测、升级、回退，后台装完自动验证并记 changelog。
- **为什么吸收**：ADR-0003 已定「harness 版本 fail-closed」，但只有失败分支，没有**操作面**。作业要「量化 Harness 效果」，前提是版本可钉、可回退、可对比——矩阵里同一 harness 版本必须能对应到一份代码 digest。
- **落点**：`harness/` 增注册表（版本 → digest → 能力声明），`benchmark/runners/matrix.py` 把 harness digest 写进 plan 与报告（现状只写 `harness_version` 字符串）。
- **验收**：未注册 harness 触发 `HARNESS_VERSION_MISMATCH` 且不调模型（已有用例保持绿）；报告含 harness digest，重跑 diff 可判定可比性；证据落 `docs/evidence/O-006.md`。

### O-7 模型用量维度扩展（P1，2 人日）

- **它怎么做**：项目/会话级 token 明细、天×小时热力图、上下文占用仪表、缓存命中率、单条模型探活。
- **为什么吸收**：本仓有 token 与延迟指标，但缺 **cache_hit / context_occupancy / 单次探活**。这三项恰是「同分不同成本」的归因依据，也是矩阵报告最容易被问到的维度。
- **落点**：`observability/telemetry.py` 指标名、`benchmark/runners/live_agent.py` 报告字段、`scripts/check_provider.py` 增单条探活输出。
- **验收**：报告 schema 新增三字段且缺数据时为 `null` 而非 0；矩阵计划声明这些字段的来源；证据落 `docs/evidence/O-007.md`。

### O-8 外部 CLI 执行器作为可选 ExecutionProvider（P2，3–5 人日）

- **它怎么做**：把 CC 子进程当作唯一执行器，平台只做编排。
- **本仓可取的部分**：作为 `ExecutionProvider` 的一个**适配器**存在（与 local / E2B 并列），用于「同一个任务换执行后端」的对照实验；绝不做内核。
- **必须写进设计的边界**：适配器内的中间状态不可重放，只能整体记账为一次长调用（一条 `provider_call` 事件 + 输入输出哈希）；租约与 fencing 仍由本仓控制面持有；适配器不可自行决定审批。
- **验收**：provider 能力协商失败时**拒绝执行**而非裸跑（沿用 ADR-0003 条件采纳的既有立场）；关闭该 provider 时全部既有测试不受影响。

## 六、明确不采纳

| 提案 | 拒绝理由 |
| --- | --- |
| 单 `Admin-Key` + 回环兜底的鉴权 | 作业明确要求用户权限隔离；单租户模型会让所有权与四眼审批无处落地 |
| 转录当长期记忆 | 无召回、无隔离、无遗忘，跨会话即失忆；且与「可重建」不变量冲突 |
| 消息流水当事件存储 | 无重放语义、无 attempt 分离、无租约归属，崩溃后无法判定提交状态 |
| 把第三方 CLI 当内核 | 授权边界与中间状态交到外部进程，破坏可重建与授权分离两条不变量 |
| 直接改其代码交作业 | 许可证禁止再分发；且 harness 非自有，无法回应「量化 Harness」 |

## 七、落地顺序与交接注意

建议顺序（每项独立可交付，互不阻塞）：

1. **O-3 脱敏截断** → 已完成（2026-12-03），见 `evidence/O-003.md`。
2. **O-1 投递回执** → 已完成（2026-12-03），见 `evidence/O-001.md`。
3. **O-4 目录约定** → 已完成（2026-12-03），见 `evidence/O-004.md`。
4. **O-2 计划级审批** → 已完成（2026-12-03），见 `evidence/O-002.md`。
5. **O-5 / O-6 / O-7** → 属能力增强，排在任何 P0 收口之后。
6. **O-8** → 只在需要「执行后端对照」实验时启动。

交接要求（对每个执行会话）：

- 动工前读 `docs/technical-plan.md` 对应章节与本文该条目，判断是否需新增 ADR；**改变事件语义或状态机必须先补 ADR**。
- 证据只认可复跑输出：命令、原始输出、哈希，落 `docs/evidence/O-xxx.md`，并在 `docs/verification-log.md` 追加一条结论；没有证据不得写「已完成」。
- 不得引入新的订阅总线、第二套队列与第二套状态机（ADR-0003 已拒绝）。
- 许可证红线：不复制其代码，不把其源码或片段带进本仓库与任何公开渠道。
