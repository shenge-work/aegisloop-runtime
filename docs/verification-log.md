# 验证记录

真实执行结果只写这里。没有本文件的记录，任何阶段不得标记为 `VERIFIED`。

> 2026-12-03 说明：本文件在补充环境验证时被整体重写，上一版本未提交到 Git，原 `ENV-001` 正文已不可恢复。`BASE-001` 已依据 `docs/evidence/BASE-001.md` 重建；其余条目为本轮实测新增。后续只追加，不覆盖。

## 索引

| 编号 | 日期 | 阶段 | 结论 |
|---|---|---|---|
| BASE-001 | 2026-12-02 | E0 | 通过（代码基线） |
| ENV-001 | 2026-12-03 | E0 | 通过（环境清单） |
| DOC-001 | 2026-12-03 | E0 | 通过（作业文档整理） |
| ENV-002 | 2026-12-03 | E0 | 通过（嵌入式 PostgreSQL + pgvector） |
| ENV-003 | 2026-12-03 | D1 前置 | 通过（真实迁移，修复配置缺陷） |
| ENV-004 | 2026-12-03 | E0 | 通过（自检脚本） |
| ENV-005 | 2026-12-03 | E0 | 通过（CI） |
| D1-001 | 2026-12-03 | D1 | 通过（PostgreSQL 持久化与事务） |
| ENV-006 | 2026-12-03 | E0 | 通过（D1 提交的 CI） |
| ENV-007 | 2026-12-03 | E0 | 通过（迁址 /Users/Shared 后重建，已被 ENV-008 取代） |
| ENV-008 | 2026-12-03 | E0 | 通过（迁址 文稿目录后重建） |
| D2-001 | 2026-12-03 | D2 | 通过（租约、fencing、取消传播） |
| D3-001 | 2026-12-03 | D3 | 通过（Reducer、重放、Checkpoint、Artifact） |
| D4-001 | 2026-12-03 | D4 | 通过（工具幂等、崩溃接续、对账、Outbox） |
| D5-001 | 2026-12-03 | D5 | 通过（MCP 注册表、工具鉴权、Skill 按需加载） |
| D6-001 | 2026-12-03 | D6 | 通过（记忆召回、隔离、冲突更新、遗忘） |
| D7-001 | 2026-12-03 | D7 | 通过（JWT 身份、审批、四层负向、审计） |
| D8-001 | 2026-12-03 | D8 | 通过（Benchmark 执行、评分、溯源） |
| D9-001 | 2026-12-03 | D9 | 通过（五镜头端到端演示） |
| D10-001 | 2026-12-03 | D10 | 通过（30 分钟长稳、公开扫描、clone 复跑） |
| D10-002 | 2026-12-03 | D10 补充 | 通过（外部 SIGKILL 后租约回收与续跑） |
| D11-001 | 2026-12-03 | D11 | 通过（P0-0 任务终态、P0-1 租约生命周期） |
| D12-001 | 2026-12-03 | D12 | 通过（P0-2 预算强制、P0-3 常驻运行时） |
| K1-001 | 2026-12-03 | K1 | 通过（KernelContext、配额、计量、审计链） |
| L2-001 | 2026-12-03 | L2 | 通过（工具与观察接入执行循环） |
| K2-001 | 2026-12-03 | K2 | 通过（风险分级与审批等待） |
| K2-002 | 2026-12-03 | K2 | 通过（调度语义、取消传播、触发器） |
| K3-001 | 2026-12-03 | K3 | 通过（span、metrics、trace 关联） |
| K3-002 | 2026-12-03 | K3 | 通过（远程 MCP 传输） |
| K3-003 | 2026-12-03 | K3 | 通过（本地两进程压测） |
| A1-001 | 2026-12-03 | A1 | 通过（类型化文件工具） |
| A1-002 | 2026-12-03 | A1 | 通过（准入与背压） |
| A1-003 | 2026-12-03 | A1 | 通过（BM25 skill 选择） |
| A2-002 | 2026-12-03 | A2 | 通过（harness 版本 fail-closed） |
| A2-001 | 2026-12-03 | A2 | 通过（渲染输入落事件） |
| SSE-001 | 2026-12-03 | API | 通过（任务事件 SSE 断点续传） |
| O-003 | 2026-12-03 | O | 通过（事件 payload 脱敏与截断） |
| O-001 | 2026-12-03 | O | 通过（投递回执作为一等事件） |
| O-002 | 2026-12-03 | O | 通过（计划级审批对象） |
| O-004 | 2026-12-03 | O | 通过（工作区三流目录） |
| P0-4 | 2026-12-03 | D12 | 通过（单任务 31 分钟，1880.9s） |
| P1-RBAC | 2026-12-03 | P1 | 通过（五角色 × 七动作、五类判定点、持久化授权） |
| P1-DEEPEVAL | 2026-12-03 | P1 | 通过（语义评分器，fake judge；真实 judge 未跑） |
| AUDIT-001 | 2026-12-03 | 文档 | 通过（文档与实现一致性复核） |

## BASE-001 · Python 3.12 基线验证

日期：2026-12-02｜证据：`docs/evidence/BASE-001.md`

- `python --version`：3.12.14。
- `make lint`：Ruff 检查通过，54 个文件格式一致。
- `make test`：25 passed。
- `make matrix`：96 组 PLANNED，`plan_digest=fbda977966c575cac307725c9ce20e2894b811d8f625dfc336174da18ee80dce`。

结论：静态检查、既有测试与矩阵生成通过。矩阵全部为 PLANNED，不代表模型质量或可靠性；不证明 PostgreSQL、Worker 恢复、MCP、长期记忆或 30min+ 能力。

## ENV-001 · 环境清单

日期：2026-12-03｜证据：`scripts/check-env.sh` 输出

| 项 | 实测值 |
|---|---|
| 操作系统 | macOS 26.2，arm64 |
| Python | 3.12.14 |
| PostgreSQL | 16.2（嵌入式） |
| pgvector | 0.6.2 |
| Docker 守护进程 | 不可用，CLI 存在 |
| Homebrew / Lima | 未安装 |
| 模型密钥 | 未配置 |

结论：本机可完成开发与测试，但不具备容器路线与真实模型跑批条件。详见 `environment.md`。

## DOC-001 · 作业文档整理

日期：2026-12-03｜命令：`lark-cli drive files list`、`drive +create-folder`、`drive +move`

- 原目录有两份候选设计文档：一份旧改造方案，一份自主设计。
- 保留自主设计文档，旧改造方案移入新建的 `归档 · 旧方案` 文件夹，不删除、可恢复。
- 复核归档与保留目录结构，确认主线唯一。

结论：保留主线唯一。旧方案仅作历史材料，不参与实现指导。

## ENV-002 · 嵌入式 PostgreSQL 与 pgvector

日期：2026-12-03｜命令：`python scripts/dev_db.py`

- 首次尝试 `pgserver` 于 Python 3.14 失败：无 `cp314` wheel。
- 改用项目 3.12 环境后成功：PostgreSQL 16.2，pgvector 0.6.2，数据目录 `.dev/pgdata`。
- 以 `cleanup_mode=None` 启动后，脚本退出数据库仍可用。

结论：在无 Docker、无 Homebrew 的机器上获得真实 PostgreSQL，可用于迁移与事务验证；不改变生产使用独立 PostgreSQL 的选型。

## ENV-003 · 初始迁移

日期：2026-12-03｜命令：`alembic upgrade head`

- 首次执行失败：`configparser.MissingSectionHeaderError`，`alembic.ini` 缺少 `[alembic]` 段头。
- 补充段头后成功，数据库得到表：`alembic_version`、`checkpoints`、`outbox`、`task_attempts`、`task_events`、`tasks`、`tool_invocations`。
- 扩展：`plpgsql 1.0`、`vector 0.6.2`；`task_events` 共 8 列。
- 重复执行 `make migrate` 无新增 upgrade，退出码 0。

结论：迁移在真实数据库上可执行且幂等。此前迁移从未连接真实数据库，属骨架遗留缺陷，已修复并记录。

## ENV-004 · 环境自检

日期：2026-12-03｜命令：`scripts/check-env.sh`

- 解释器 3.12，依赖 fastapi、pydantic、pydantic_settings、sqlalchemy、asyncpg、alembic 全部可导入。
- `DATABASE_URL` 指向嵌入式 PostgreSQL 时可建立真实连接。
- Docker 与两个模型密钥标记为 optional。
- 输出 `Result: READY (3 optional item(s) missing)`，退出码 0。

结论：阻断项为零，环境达到可开发状态。

## ENV-005 · 持续集成

日期：2026-12-03｜提交：`16c02c3`｜证据：GitHub Actions 运行 `CI / test`

- 平台：ubuntu-latest，Python 3.12，`pip install -e ".[dev]"`（不含 `local-db`，不引入嵌入式数据库）。
- 步骤：Ruff lint、Ruff format、pytest 全部通过。
- 结论：`dev` 与 `local-db` 分组隔离有效，本地专属依赖不会阻断 CI。

## D1-001 · PostgreSQL 持久化与事务边界

日期：2026-12-03｜证据：`docs/evidence/D1-001.md`

- 迁移 `0002_client_request_id` 在真实 PostgreSQL 上执行成功，新增 `tasks.client_request_id` 与唯一约束 `(tenant_id, user_id, client_request_id)`。
- 同一组契约测试在内存与 PostgreSQL 两个后端各跑一遍，共 42 项通过：创建幂等、换目标拒绝、事件序号严格递增、增量读取、非所有者不可见、乐观版本冲突、过期序号拒绝。
- 事务回滚：任务已插入、事件序列化失败时整笔回滚，表中无半提交行。
- 跨进程持久化：以 `PERSISTENCE_BACKEND=postgres` 创建任务后重启服务，任务与 `event_seq=1` 的事件仍可读取。

结论：D1 的存储与事务契约成立；内存适配器仅作开发便利，不再承担持久化承诺。

## ENV-006 · D1 提交的持续集成

日期：2026-12-03｜提交：`8db7206`｜证据：GitHub Actions 运行 `CI / test`

- ubuntu-latest + Python 3.12，`pip install -e ".[dev]"`，Ruff 与 pytest 通过。
- 无 `AEGISLOOP_TEST_DATABASE_URL` 时 PostgreSQL 契约与集成用例自动跳过，内存契约仍完整执行。

结论：新增持久化代码未破坏无数据库环境下的 CI，PostgreSQL 用例只在显式提供连接串时运行。

## ENV-007 · 迁址到公共目录后重建

日期：2026-12-03｜位置：`一处共享目录`

- 迁移前停止嵌入式 PostgreSQL，整目录移动到 `一处共享目录`，Git 历史与远端一致。
- 因 `.venv` 与 `.dev/pgdata` 内含绝对路径，删除后重建：`uv venv --python 3.12` + `uv pip install -e ".[dev,local-db]"`。
- `scripts/dev_db.py` 重新初始化 PostgreSQL 16.2 + pgvector 0.6.2，`alembic upgrade head` 从空库执行 `0001_initial` 与 `0002_client_request_id`。
- `scripts/check-env.sh` → `Result: READY`；`ruff` 通过；含 PostgreSQL 的 42 项测试全部通过。

结论：项目位置变更不影响代码与迁移，环境可按 `environment.md` 从零重建。

## ENV-008 · 迁址到文稿目录

日期：2026-12-03｜位置：`~/Documents/aegisloop-runtime`

- 按要求从共享目录移动到 `~/Documents`（Finder 中的“文稿”），Git 历史与远端 `56ae79b` 一致。
- 同样因 `.venv` 与 `.dev/pgdata` 内含旧绝对路径，删除重建：Python 3.12.14、`.[dev,local-db]`、PostgreSQL 16.2 + pgvector 0.6.2。
- `alembic upgrade head` 从空库执行 `0001_initial` 与 `0002_client_request_id`；`check-env.sh` 输出 READY。
- `ruff` 通过，42 项测试（含 PostgreSQL 契约与集成用例）全部通过。

结论：项目稳定落在文稿目录，环境可按 `environment.md` 从零重建；此前的 共享目录 位置已空。

## D2-001 · 租约、fencing 与取消传播

日期：2026-12-03｜证据：`docs/evidence/D2-001.md`

- 迁移 `0003_attempt_lease` 在真实 PostgreSQL 上执行成功，新增 `task_attempts.created_at` 与 `(task_id, fencing_token)` 唯一约束。
- 租约契约在内存与 PostgreSQL 两个后端各执行一遍：领取、拒绝重复领取、心跳续租、过期回收、token 递增、旧 token 校验失败、取消后不可领取。
- 100 个并发领取在 `FOR UPDATE SKIP LOCKED` 下只有 1 个获得租约。
- `scripts/lease_race.py` 用两个真实操作系统进程竞争同一 attempt，结果 `[('worker-1', None), ('worker-0', 1)]`。
- 持租约者可提交事件；任务取消后迟到提交被拒且事件数不变；租约过期接管后旧 Worker 提交失败、新 Worker 提交成功。

结论：D2 成立。租约持有与提交资格以数据库状态为准，进程内缓存无法越权写入。

## D3-001 · Reducer、重放、Checkpoint 与 Artifact

日期：2026-12-03｜证据：`docs/evidence/D3-001.md`

- 新增纯函数 Reducer：同一事件序列两次归约得到相同 `state_hash`；序号断档、跨任务事件、未知事件类型均拒绝。
- Checkpoint 在内存与 PostgreSQL 两个后端各实现一份；20 事件全量重放后保存，追加 10 事件，增量重放与强制全量重放的哈希一致。
- 篡改 Checkpoint 的 `state_json` 后，重放识别哈希不匹配并标记丢弃，回退到事件 0，结果与干净重放一致；跨 harness 版本的 Checkpoint 同样被忽略。
- 1 MB 模型输出写入 Artifact，事件 payload 序列化小于 1 KB，只保留 URI、哈希、大小与摘要；按 URI 可取回等长内容。
- `AgentLoop` 按步保存 Checkpoint，第 2 次模型调用后记录的 `last_event_seq=3`，哈希与该步状态一致。
- 全量测试 74 项通过（含 PostgreSQL 分支）。

结论：D3 成立。状态可由事件完全重建，Checkpoint 只是可丢弃的加速缓存。

## D4-001 · 工具幂等、崩溃窗口与 Outbox

日期：2026-12-03｜证据：`docs/evidence/D4-001.md`

- `tool_invocations` 以幂等键为主键；同一 key 二次执行返回缓存，工具调用计数为 1；同 key 换参数抛冲突。
- 模拟“写完 STARTED 后进程消失”，过期接续后工具只执行一次，`attempt_count=2`，外部副作用记录仍为 1 条。
- 非重试安全工具在过期接续时不再调用，状态转为 `UNKNOWN` 并写明 `ReconcileRequired`；对账 `resolve` 后读取缓存，工具调用计数为 0。
- Outbox 与任务创建事件同事务：回滚后消息不存在，提交后存在；处理器失败则消息保持待发布、尝试次数递增，重试后消费方按消息 id 去重。
- 迁移 `0004_tool_outcomes` 在真实 PostgreSQL 上执行，新增列已核对；全量测试 98 项通过。

结论：D4 成立。外部副作用有稳定幂等键与不可确认时的对账出口，Outbox 保证事件与通知同生共死。

## D5-001 · MCP Registry、工具鉴权与 Skill 按需加载

日期：2026-12-03｜证据：`docs/evidence/D5-001.md`

- 本地 MCP Server 完成 `tools/list` 与 `tools/call`；注册时对工具列表做 sha256 固定，注册后改动工具列表再解析即抛冲突。
- 只持有 `docs:read` 的调用方看不到 `write`，直接调用同样抛 `Forbidden`；空 scope 工具默认拒绝。
- 缺字段、空串与未声明字段均被 JSON Schema 拦截；非法 schema 在注册时即被拒绝。
- 规划只拿摘要，选中后才取正文并核对 checksum；正文被替换抛 `SkillIntegrityError`；发布新版本不改变运行中任务的旧版本内容。
- 全量测试 115 项通过。

结论：D5 成立。工具可见性、可调用性与 Skill 内容完整性都有独立且可复现的检查点；Trace 接线留待 D7。

## D6-001 · 长期记忆、pgvector 预过滤与遗忘

日期：2026-12-03｜证据：`docs/evidence/D6-001.md`

- 迁移 `0005_memory` 在真实 PostgreSQL 建表，`embedding` 为 `vector(8)`，pgvector 0.6.2 可用。
- 同用户两条不同任务的记忆可同时召回，按向量距离排序。
- 跨用户召回为空、按 id 读取为 `None`、遗忘抛 `Forbidden`。
- supersede 后只返回新事实，旧记录仍存在但被 `superseded_by` 隐藏。
- 遗忘后直接查库：`content` 为空字符串、`deleted_at` 非空，原文不在库内。
- 全量测试 129 项通过。

结论：D6 成立。记忆的写入有闸门，召回先隔离再算距离，遗忘留下的是无原文墓碑。

## D7-001 · 生产身份、审批与审计

日期：2026-12-03｜证据：`docs/evidence/D7-001.md`

- 生产模式只接受 JWT；本地 token 与匿名请求均 401。过期、错误 audience、被改签名、未知 tenant claim 全部拒绝。
- 审批采用四眼原则：请求者不能自批；无 decide scope 与不存在返回同一 `ResourceNotFound`；过期转 `EXPIRED`；消费只能一次。
- 审计追加记录审批请求、决定、消费，均带 `policy_version` 与 `trace_id`；工具拒绝也写入审计，`trace_id` 取幂等键。
- Artifact 增加归属包装，跨用户与未知 URI 返回一致的 `ResourceNotFound`。
- 迁移 `0006_governance` 建 `approvals` 与 `audit_log`；全量 151 项通过、1 项跳过。

结论：D7 成立。身份、审批、审计三件事都落在真实的持久化记录上，四层入口的负向行为一致。

## D8-001 · Benchmark 执行、评分与溯源

日期：2026-12-03｜证据：`docs/evidence/D8-001.md`

- `benchmark/runners/execute.py` 用真实 `AgentLoop` 驱动确定性模型执行计划；每条结果带 `run_id`、commit、请求模型与解析版本、Harness、原始响应、已提交 payload、`state_hash` 与书面评分理由。
- 评分器按里程碑覆盖率判分；JSON Schema 用例要求最终答案可解析，Artifact 用例要求提交的 payload 含 `artifact_uri`；缺项写明缺失。
- 实测 32 组全部完成，报告 `completed=32`、`failed=0`、`planned_unexecuted=64`、`mean_score=0.875`（一个用例被评分器按规则判 0）。
- 上传失败只把同步状态记为 `failed`，磁盘原始结果逐字节不变；`PLANNED` 不进入完成数或成功率。
- 全量 155 项通过、1 项跳过。

结论：D8 校准路径成立。管道、溯源、评分与报告都可复跑；真实模型质量结论因缺少凭据暂不宣称。

## D9-001 · 通用端到端演示

日期：2026-12-03｜证据：`docs/evidence/D9-001.md`

- `demo/worker.py` 是真实子进程，连 PostgreSQL 领取租约、重放事件、逐步提交；`--crash-after N` 用 `os._exit(137)` 硬退出。
- 正常镜头 6 个事件序号连续，3 次模型决策、2 次工具调用，产物读回与源文逐字节一致。
- 恢复镜头崩溃在 seq 3，租约过期后 reaper 回收，重启跑到 6；归一化状态哈希与不中断参照相等。
- 越权读取与未知 URI 都返回 `ResourceNotFound`；同一幂等键两次写工具只执行一次。
- 未审批时 worker 退出码 3，不产生产物；`make demo` 一条命令复跑五镜头。
- 全量 160 项通过、1 项跳过。

结论：D9 成立。统一命令可复现五个镜头，事件无缺口，恢复状态一致，越权与重复副作用均可观察。

## D10-001 · 长稳与发布门禁

日期：2026-12-03｜证据：`docs/evidence/D10-001.md`

- `scripts/soak.py` 每轮创建任务并启动真实 Worker 子进程，断言事件序号连续；按轮次注入崩溃（退出码 137 + 租约过期 + reaper + 重启）、双 Worker 抢同一任务、同幂等键重复投递，墙钟只控制时长。
- 首轮 30 分钟 `tasks=3050`、`failures=10`（0.33%）：空 stderr 的非零退出、事件少一个、`ReducerError: Expected event_seq 3, got 1`。根因是 Worker 从全局队列领取任意 attempt 并 `complete` 别的任务；修复为定向领取 `claim_task(task_id, ...)`，并加回归测试 `tests/integration/test_claim_targeting.py`。
- 修复后 5 分钟 `tasks=540`、`failures=0`。
- 定向领取后第二轮 30 分钟仍有 2 次失败（`tasks=3196`、0.06%），是 `available_at` 与领取时刻的微秒级错位；领取比较改用 `now + 1 秒` 的显式容差参数，Worker 领取失败以 0.5 秒间隔重试至多 4 次。
- 第三轮 30 分钟：`tasks=3050`、`completed=3050`、`failures=0`、`recoveries=101`、`races=51`、`duplicate_checks=203`、`event_gaps=0`、`duration_seconds=1800.1`。
- `scripts/scan_public.py` 扫当前树与 `git log -p --all`：0 命中（`scan_exit=0`）。
- 全新 clone（`/tmp` 下，不复用任何本地缓存）：`make setup/db-up/migrate` 后 `160 passed, 1 skipped`；`make demo` 五镜头全部通过。
- `make lint`、`git diff --check` 干净；CI ruff 范围覆盖 `src benchmark demo scripts tests`。

结论：D10 成立。0.33% 的失败已定位为跨任务领取污染并修复，长稳、扫描与全新环境复跑均有可复跑证据；真实模型路径因缺少凭据未执行，不对模型质量作结论。

## D10-002 · 外部 SIGKILL 恢复

日期：2026-12-03｜证据：`docs/evidence/D10-002.md`

- `demo/worker.py` 新增 `--pause-after N`，在提交 N 个事件后停住等待外部信号；`demo/external_kill.py` 轮询到 3 个事件落库后对进程发 `SIGKILL`。
- 实测进程返回 `-9`；被杀时 3 个事件，租约过期后 reaper 回收 1 个 attempt，重启跑到 6 个，序号无缺口，归一化哈希与不中断参照一致。
- `tests/integration/test_external_kill.py` 通过；`make kill-demo` 可复跑。
- 边界：单机、5 秒租约、无心跳协程、只杀一次。

结论：D10 补充成立。崩溃注入不再只依赖进程内退出，外部 `kill -9` 的信号路径与恢复结果都有可复跑证据。

## D11-001 · P0-0 任务终态与 P0-1 租约生命周期

日期：2026-12-03｜证据：`docs/evidence/D11-001.md`

- 新增 `TASK_SUCCEEDED`、`TASK_FAILED`、`APPROVAL_REQUESTED`、`APPROVAL_EXPIRED`；`PostgresTaskProjector` 在事件事务内按 version 更新任务行，正常任务不再停在 PENDING。
- `LeaseKeeper` 后台续租；Worker 在 handler 与租约丢失之间竞速，丢失即取消 handler 并拒绝 `complete`；模型步加 45 秒超时。
- `make demo` 五镜头通过：正常镜头 8 个事件，恢复镜头崩溃在 seq 4、reaped 2 个 attempt、最终 8 个事件、序号无缺口、状态哈希与参照一致。
- 演示库任务行：`SUCCEEDED 7 / RUNNING 1 / PENDING 1`；RUNNING 为审批门禁镜头，PENDING 为更早失败演示遗留的未入队参考任务。
- 全量 192 项收集，191 通过、1 跳过；`ruff check` 与 `ruff format --check` 干净。

结论：P0-0、P0-1 成立。任务终态与长 handler 保活都有可复跑证据；审批门禁终态与单任务 30 分钟证据分别留给 P0-3、P0-4。

## D12-001 · P0-2 预算强制与 P0-3 常驻运行时

日期：2026-12-03｜证据：`docs/evidence/D12-001.md`

- 预算进入 `TaskState`，模型调用前查 `max_tokens`、工具调用前查 `max_tool_calls`；超限提交 `TASK_FAILED`（`BUDGET_EXHAUSTED`），不再继续产生副作用。
- 迁移 `0008_budget_usage` 增加 `tokens_used`、`tool_calls_used`、`cost_micros`；投影器按事件增量更新。
- `POST /v1/tasks` 在同一事务内入队首个 attempt；`0009_open_attempt_unique` 保证一个任务只有一个打开中的 attempt，重复入队返回 Conflict。
- `aegisloop-worker` 启动 WorkerPool + Reaper + OutboxDispatcher + ApprovalSweeper；创建后不手工入队，任务在测试中跑到 `SUCCEEDED`。
- 审批过期扫描把 pending 审批置 `EXPIRED`，任务追加 `APPROVAL_EXPIRED` 并投影为 FAILED。
- 新增 6 项集成/恢复测试通过；全量 210 项收集，209 通过、1 跳过；ruff 干净。

结论：P0-2、P0-3 成立。入口到执行的闭环、预算硬约束与审批过期都有真实 PostgreSQL 证据；工具注册表与 outbox sink 仍留到后续阶段。

## K1-001 · 内核地基：KernelContext、配额、计量与审计链

日期：2026-12-03｜迁移：`0010_kernel`

- 新增 `KernelContext`（`IdentityContext` 子类，带 `trace_id` / `request_id`）。`POST /v1/tasks` 从 `X-Trace-Id` 取关联 ID 并写入 `TASK_CREATED`；Reducer 在任务状态中保留 `tenant_id` 与 `trace_id`。
- 新增 `tenants`、`tenant_quotas`、`meter_events`、`usage_ledger` 四张表。`usage_ledger` 由计量事件在同一事务内 upsert，可从 `meter_events` 全量重建。
- `TaskRunner` 把模型用量转成 `MeterEvent`，与 `MODEL_RESULT_COMMITTED` 同事务提交；事务回滚后事件与计量都不存在（Postgres 用例验证）。
- 审计链按租户封链：`entry_hash = sha256(prev_hash|canonical(entry))`，Postgres 侧用 `pg_advisory_xact_lock` 串行化链增长；`GET /v1/audit/verify` 返回首个断点与链外遗留行数。
- 配额准入在 `TaskService.create_task` 内、创建之前执行：并发、日任务数、月 token、月成本四项任一超限即返回 429，不产生事件、Attempt 或任务行。
- 新增 34 项测试：审计篡改（内存与 DB 两层）、配额拒绝无副作用、计量单价冻结与账本重建、5 个 Postgres 内核用例、6 个治理 API 用例。真实 PostgreSQL：`243 passed, 1 skipped`；`ruff check` 与 `ruff format --check` 干净。

结论：K1 成立。计量与业务事件同源、审计可被外部验证、配额拒绝无副作用，三点都有可复跑证据。策略包、触发器、span 与远程 MCP 分别留给 K2/K3。

## L2-001 · 执行内核接线：工具与观察真正进入循环

日期：2026-12-03｜代码：`src/aegisloop/harness/`、`execution/runner.py`、`execution/daemon.py`

- `TaskRunner` 改为事件驱动的单步循环：重建 `TaskState` 与 transcript → 组上下文 → 一次模型调用 → 提交模型结果（同事务计量）→ 解析命令 → final / tool / invalid 三分支；工具结果再作为 observation 进入下一步。
- transcript 只从已提交事件还原：Reducer 不存正文，worker 重启、换机、重放都不会丢失或臆造对话。
- `TASK_CREATED` 增记 `user_id` 与准入 `scopes`；执行身份只带这两项，工具可见集与网关校验都以此为准，执行期不能自我提权。
- 工具键 `tenant|task|step_seq|tool` 在重放时保持不变，Postgres 用例验证同一步重复派发只产生一次成功调用。
- daemon 装配 `runtime` 内置工具（`echo`、`now`）、`McpGateway`、`ToolExecutor` 与审计存储，生产路径不再有"无工具"空窗。
- 新增 10 项单元与 3 项真实 PostgreSQL 集成用例；全量 `257 passed, 1 skipped`（原 243）；ruff check/format 干净。

结论：L2 成立。"工具与记忆进循环"的第一半（工具、观察、计量、幂等）已闭环；记忆 provider 注入与审批等待分别留给 L2 续做与 K2。

## K2-001 · 风险分级与审批等待进入执行链路

日期：2026-12-03｜代码：`security/policy.py`、`harness/dispatcher.py`、`domain/reducer.py`、`execution/runner.py`、`infrastructure/persistence/approval_resume.py`

- `PolicyBundle` 提供版本、审批阈值、默认风险、按工具覆盖与拒绝名单；`DefaultPolicyEngine.assess` 先准入后分级，准入失败不进入风险比较。
- `ToolDescriptor` 增加 `risk`；工具绑定把风险带进 prompt（`requires_approval`），模型能看见哪些调用会停下来。
- 高风险调用提交 `APPROVAL_REQUESTED` 后任务置 `WAITING_APPROVAL`，worker 返回不占租约；批准后 resumer 提交 `APPROVAL_DECIDED` 并唤醒 attempt，执行的是事件里固化的那次调用，不重新问模型。
- 审批消费先于派发：未批准、动作/scope 不符、过期、已消费都会以 `APPROVAL_INVALID` 失败；决策 id 与挂起动作不一致则 `APPROVAL_MISMATCH`。
- 决策与租约竞争时用 savepoint 捕获唯一约束冲突，把同一 attempt 重置为 `QUEUED`；claim 递增 fencing token，旧持有者无法重复提交。
- 新增 9 项单元与 4 项真实 PostgreSQL 集成用例；全量 `269 passed, 1 skipped`（原 256）；ruff check/format 干净。

结论：K2-001 成立。"高风险动作进入审批边界"从一句口号变成可复跑的四条路径：挂起、批准执行、拒绝收尾、决策撞租约。触发器、优先级、公平性与取消传播仍留给 K2 其余部分。

## K2-002 · 调度语义、取消传播与触发器

日期：2026-12-03｜代码：`application/tasks.py`、`infrastructure/persistence/postgres.py`、`domain/trigger.py`、`application/triggers.py`、`execution/trigger_scheduler.py`、`api/routes/triggers.py`、`migrations/versions/0011_schedule.py`

- claim 改为三层排序：同租户在飞 attempt 数升序 → `priority` 降序 → `available_at`/`created_at` 升序；`SKIP LOCKED` 只锁 attempt 行，候选对 `tasks` 用 `LEFT JOIN`，孤儿 attempt 仍可认领。
- `Attempt.priority` 与 `TaskService.create_task(priority, run_at)` 落地；`run_at` 直接映射到 `available_at`，未到时间不可认领。
- 取消语义修正：`PENDING` 直接终态并丢弃排队 attempt；运行中任务停在 `CANCELING` 且**保留租约**，由 worker 在下一步边界提交 `TASK_CANCELED`；没有打开 attempt 时控制面直接收尾。早期"先撤 attempt 再观察"会让 fenced 提交失败、任务卡死，已废弃。
- 触发器：`Trigger`（interval/once）+ Postgres/InMemory store + `TriggerService` + `TriggerScheduler`；每槽位用 `client_request_id=trigger:<id>:<next_run_at>` 保证只建一个任务，`advance` 用 `next_run_at == expected` 做 CAS，once 触发后禁用。
- API 增 `POST/GET/DELETE /v1/triggers`，scope 为 `triggers:write`/`triggers:read`；daemon 增 `trigger_poll_interval_seconds`（默认 5s）的调度循环；迁移 `0011_schedule` 已应用。
- 新增 12 项测试（10 项真实 PostgreSQL + 2 项 API）；全量 `281 passed, 1 skipped`（原 269）；ruff check/format 干净。

结论：K2-002 成立。优先级、延迟执行、租户公平、取消传播与时间触发器进入同一条可复跑的调度链路；事件触发器与审批升级仍未做。

## K3-001 · 可观测性：span、metrics 与 trace 关联

日期：2026-12-03｜代码：`observability/telemetry.py`、`observability/tracing.py`、`execution/runner.py`、`harness/dispatcher.py`、`api/routes/tasks.py`、`benchmark/runners/execute.py`

- 三层 span：`task.attempt` → `agent.step` → `tool.call`；步骤 span 包住一次模型决策与命令解析，工具 span 用 `ContextVar` 继承步骤上下文，异步边界不丢父子关系。
- 四类指标进全局 meter：事件计数、终态计数、模型调用/ token / 延迟、步骤延迟、工具调用；指标属性刻意不含 tenant/user/task 等高基数字段。
- 无 provider 时全部 no-op；配置 `otel_exporter_otlp_endpoint` 时 span 与 metric 同时走 OTLP；daemon 把同一份 `Telemetry` 交给 runner 与 dispatcher。
- 新增 `GET /v1/tasks/{task_id}/trace`：返回 trace_id、状态、起止时间、耗时与有序事件链；失败任务可从一个 trace_id 还原 `TASK_CREATED … TASK_FAILED`。
- benchmark 的 `trace_id = run_id` 并写入该用例的 `TASK_CREATED` payload，结果与原始事件可互相回查。
- 新增 5 项测试（2 单元 + 2 真实 PostgreSQL + 1 API）；全量 `287 passed, 1 skipped`（原 281）；ruff check/format 干净。

结论：K3-001 成立。可观测从"只初始化了 OTel"变成"有 span、有指标、有 trace 查询"；远程 MCP transport 与多机压测仍未做。

## K3-002 · 远程 MCP 传输

日期：2026-12-03｜代码：`mcp/remote.py`、`mcp/registry.py`、`core/config.py`、`execution/daemon.py`

- registry 的服务类型放宽为 `McpServerLike`，远端服务与本地服务实现同一个 `handle` 契约，checksum、gateway、scope、幂等层全部复用。
- `RemoteMcpServer` 用 HTTP JSON-RPC：发现时把 `inputSchema`/`requiredScope`/`risk` 映射到内部描述符，远端风险默认 `medium`；调用带 `_meta.idempotencyKey` 与 `Idempotency-Key` 头、可选 Bearer token，并把 `structuredContent` / `content[].json` 归一成 observation。
- 每次调用前重拉 `tools/list` 比对 checksum，注册后清单漂移返回 `-32001`，gateway 转工具失败；连接失败、超时、非 2xx、坏 JSON 都返回 `-32000`，不把半截响应当成功。
- `REMOTE_MCP_SERVERS`（JSON 数组）与 `REMOTE_MCP_TIMEOUT_SECONDS` 落地；worker 启动时 fail-closed 挂载，daemon 持有并关闭共享 httpx 客户端。
- 新增 7 项单元用例（ASGI 真实 HTTP 序列化、双头、归一、漂移、503、registry checksum、配置解析）；全量 `293 passed, 1 skipped`（原 286）；ruff check/format 干净。

结论：K3-002 成立。工具层从"只有进程内"扩展到"可挂远端服务且不放松治理"；SSE/initialize 会话与多机压测仍未做。


## K3-003 · 本地两进程压测

日期：2026-12-03｜代码：`infrastructure/models/fake.py`、`execution/daemon.py`、`scripts/load_two_workers.py`、`tests/unit/test_load_report.py`

- 新增 `FakeToolCallingProvider`：按 transcript 是否已有 `[result from ` 决定返回 `runtime.echo` 调用或 `final_answer`；无进程内状态，重放与换进程决策一致。`build_model` 增加 `llm_provider == "fake_tool"` 分支。
- `scripts/load_two_workers.py`：默认清开发库 → 起 2 个独立 worker 进程（各 2 并发，lease 10s / heartbeat 3s / step timeout 5s / poll 0.2s）→ 1 个 warmup 任务 → 清库 → 投 40 个双租户任务 → 等终态 → SIGINT 收尾 → 从数据库汇总报告并断言。
- 实测：40/40 `SUCCEEDED`；wall 0.566s，70.7 任务/秒；排队延迟 p50 232ms / p95 339ms / max 343ms（受 0.2s 轮询与瞬时投递影响）；worker-0 与 worker-1 各认领 20；40 次工具调用全部成功且 `attempt_count=1`；每任务 attempts=1、2 条模型结果、1 条工具结果。
- 报告落盘 `docs/load-two-workers.json`（run `759b4a35`）；`assert_report` 对终态、工具次数/状态/attempt_count、每任务事件数、attempts 与 owner 数逐项校验。
- 新增 4 项单元用例（报告汇总、重复执行被拒、单 owner 被拒、百分位）；全量 `297 passed, 1 skipped`（原 293）；ruff check/format 干净。

结论：K3-003 成立（本地两进程模拟）。两个独立 worker 进程在真实 PostgreSQL 上并发认领同一批任务，40 个任务全部完成且每个副作用只发生一次；这不替代跨主机、网络分区与故障注入压测。

## A1-001 · 类型化文件工具

日期：2026-12-03｜代码：`infrastructure/tools/files.py`、`infrastructure/tools/__init__.py`、`core/config.py`、`execution/daemon.py`、`tests/unit/test_file_tools.py`

- 新增 `FileTools` 与四个工具：`read_file`、`write_file`、`patch`、`search_files`，注册在既有 `runtime` 本地 MCP server，复用 `tools/list`、`tools/call`、checksum 与幂等执行路径。
- 路径在 `resolve(strict=False)` 展开 `..` 与 symlink 后必须相对根；`../../etc/passwd`、根外 symlink 都返回 `path_out_of_root`。单文件默认上限 1 MiB，超限拒绝不截断。
- `write_file` 用同目录临时文件 + `os.replace` 原子替换；`patch` 精确匹配，歧义时要求 `replace_all`；`search_files` 返回 `路径:行号:内容`。
- 写类工具声明 `risk=high`，默认策略下 `ToolDispatcher.assess_for` 返回 `approve`，进入既有 `WAITING_APPROVAL` 路径；读类工具为 low，缺 `tools:call` scope 时 gateway 直接 `Forbidden` 并审计。
- 配置新增 `FILE_TOOL_ROOT`（默认 `.`）与 `FILE_TOOL_MAX_BYTES`（默认 1048576）；daemon 启动时传入。
- 新增 7 项单元用例；全量 `304 passed, 1 skipped`（原 297）；ruff check/format 干净。

结论：A1-001 成立。类型化文件工具进入同一治理链，根约束与大小上限在工具内部强制执行，写操作没有绕过审批。

## A1-002 · 准入与背压

日期：2026-12-03｜代码：`domain/errors.py`、`application/tasks.py`、`application/ports.py`、`infrastructure/persistence/postgres.py`、`infrastructure/persistence/in_memory.py`、`core/config.py`、`api/app.py`、`execution/daemon.py`、`execution/runner.py`、`execution/queue_depth.py`、`observability/telemetry.py`

- `TaskService(max_inflight)` 在查重、租户配额之后检查全局非终态任务数；超限抛 `QueueSaturated(limit, used)`，事务回滚，不写任务、不写 `TASK_CREATED`、不入 attempt。
- PostgreSQL 用 `pg_advisory_xact_lock(hashtext('aegisloop:admission'))` 把准入计数与插入串行化到同一事务提交；两个并发创建只允许一个成功。
- API 把 `QueueSaturated` 映射 429，异常处理器计 `aegisloop.admission.rejections`；`QueueDepthMonitor` 每 15 秒按 tenant/status 写 `aegisloop.queue.depth`。
- daemon 按 `MODEL_CONCURRENCY` / `TOOL_CONCURRENCY` 各建一个进程内 `asyncio.Semaphore`，分别包住模型调用与工具派发；0 表示不建闸，保持基线行为。
- 新增 `tests/unit/test_admission_backpressure.py`（3）、`tests/integration/test_admission_gate.py`（3，含两个并发创建、队列深度、模型闸峰值 1）、`tests/integration/test_backpressure_api.py`（1，HTTP 429）。
- 全量 `311 passed, 1 skipped`（原 304）；ruff check/format 干净。
- 前后压测：改动前 run `759b4a35`，40/40、70.7 任务/秒、p50 232.47ms、20/20；改动后 run `e5ef4212`，40/40、70.7 任务/秒、p50 182.8ms、19/21。默认关闭新闸，未见退化。报告 `docs/load-two-workers.json`，改动前副本 `docs/load-two-workers-before-a1-002.json`。

结论：A1-002 成立。创建路径有了可拒绝的全局闸，模型与工具各有独立进程内并发闸，队列深度可直接观测；跨进程全局闸、`Retry-After`、公平准入与主动 429 压测仍属后续工作。

## A1-003 · BM25 skill 选择与选择事件

日期：2026-12-03｜代码：`skills/bm25.py`、`skills/loader.py`、`skills/roster.py`、`skills/reranker.py`、`domain/enums.py`、`domain/reducer.py`、`execution/runner.py`、`harness/context.py`、`core/config.py`、`execution/daemon.py`

- BM25 用英文小写词（停用词过滤）与中文汉字二元组；排序 `(-score, id)`，同分不依赖 roster 顺序。
- `SkillSelector.select` 返回带 `checksum`/`score`/`reason`/`ranker` 的短名单；`shortlist` 保持原三项元数据视图。
- Runner 在首个模型调用前选一次并提交 `SKILL_SELECTED`；reducer 累积 `selected_skills`，重放不重选。未命中不写事件，上下文写 `[skills] 本回合无匹配 skill`。
- `SKILL_ROSTER_PATH` 支持可选 `instructions`：全部条目带正文时启动校验 sha256，并经 `SkillLoader.load` 注入；混合形态与 checksum 不符 fail-closed。
- 外部 reranker 仅 flag 打开，3 秒超时、无重试、失败回退 BM25 并冷却 60 秒，缺 URL/key 直接跳过；只允许重排候选。
- 新增 20 项用例：BM25 中英文、同分、空结果、limit、reranker 重排/异常/超时/缺 key、roster 解析/checksum、20 条查询快照、runner 事件顺序/重放/未命中/正文注入。
- 全量 `331 passed, 1 skipped`（原 311）；ruff check/format 干净。
- 固定 roster 与 20 条查询落在 `benchmark/cases/skill-selection.json`。

结论：A1-003 成立。技能匹配从关键词交集变为可审计的 BM25 短名单，选择结果进入事件流并可重放；正文只在命中后经校验的 `SkillLoader` 注入。向量召回、中文分词器、技能市场与具体厂商 reranker 仍未做。

## A2-002 · harness 版本 fail-closed

日期：2026-12-03｜代码：`core/config.py`、`execution/runner.py`、`execution/daemon.py`、`tests/unit/test_harness_version_config.py`、`tests/integration/test_harness_version_gate.py`

- `REGISTERED_HARNESS_VERSIONS` 默认 `h1-basic-v1`，逗号切分去空白；空清单启动即失败。
- `TaskRunner` 在 `_load` 后、`TASK_STARTED` 前比对 `state.harness_version`；不匹配写 `TASK_FAILED`，`failure.code=HARNESS_VERSION_MISMATCH`，附 `pinned`/`registered`，不写 `TASK_STARTED`，不调模型。
- daemon 把配置注册表传入 runner；未传注册表的 soak/历史 runner 保持原行为。
- checkpoint 版本比较保留：不一致只回退全量重放，与执行许可互不替代。
- 新增 5 项用例（unit 3、integration 2）；全量 `337 passed, 1 skipped`（原 331）；ruff 干净。

结论：A2-002 成立。版本从标签变成执行许可，失败发生在任务开始之前且不留假开始记录。

## SSE-001 · 任务事件 SSE 断点续传

日期：2026-12-03｜代码：`api/routes/tasks.py`、`tests/unit/test_sse_stream.py`

- 新增 `GET /v1/tasks/{task_id}/stream`，按 `event_seq` 输出 SSE；支持 `after` 与 `Last-Event-ID`，取较大值续读。
- 响应开始前校验任务所有权，未授权不建立长连接；终态后补读一次尾事件再关闭，避免漏掉最后一条。
- 空闲每 15 秒发 `: keep-alive`；轮询间隔 0.5 秒。
- 新增 3 项单元用例，覆盖游标优先级、帧格式、按游标重放与终态关闭；手工冒烟验证 `after=0` 收到 `TASK_CREATED`、`Last-Event-ID=1` 不重放。
- 未改 runner、事件类型与 `TaskState`，`/events` 轮询接口保持原样。

结论：SSE-001 成立。事件流具备了断线重连的 API 入口；当前是数据库轮询，控制台切换与高并发推送仍未做。

## A2-001 · 渲染输入落事件（合并记录）

日期：2026-12-03｜代码：`domain/enums.py`、`domain/reducer.py`、`harness/context.py`、`execution/runner.py`、`harness/dispatcher.py`、`core/config.py`、`execution/daemon.py`

> 本条合并了两个并行会话各自追加的 A2-001 记录（原先重复两条，计数分别为 346 与 345），以下为合并后的事实口径。

- `ContextBuilder` 输出 `render_hash`/`prompt_chars`/`omitted_steps`/`tools_fingerprint`/`tool_count`；每次 `model.invoke` 前提交一条 `PROMPT_RENDERED`，顺序在 `MODEL_RESULT_COMMITTED` 之前；payload 另含 `skills`、`harness_version`、`model`、`step_seq`、`prompt_body`。
- `PROMPT_RENDER_MODE` 支持 `artifact`、`inline`、`hash`：`artifact` 正文进内容寻址 Artifact（daemon 默认 `LocalArtifactStore(.dev/artifacts)`），`inline` 仅小 prompt，`hash` 不落正文。
- **修复**：提交 `PROMPT_RENDERED` 后本地 `state` 未推进 `last_event_seq`，下一步会被 reducer 判为事件缺口；现在提交后立即 `apply` 该事件。
- reducer 显式忽略该事件；`state_hash` 语义面排除 `last_event_seq`，checkpoint 单独绑定位置，因此事件不改变语义哈希、`model_calls` 与预算。
- 同步 demo 与三处既有事件序列断言；新增 6 项用例（unit + integration 合计），覆盖确定性哈希、省略计数、状态哈希不变、Artifact 字节回读、事件顺序与重放。
- 定向 `pytest -k "prompt_render or replay or state_hash"` 全绿（PostgreSQL 用例需 `AEGISLOOP_TEST_DATABASE_URL`，缺省时跳过）；全量（独立库）`347 passed, 1 skipped`；ruff 干净。

结论：A2-001 成立。模型看到的输入在调用前成为可核对事实，正文可按哈希读回；它只记账，不推进任务语义，输入侧的可重建性从“输出记录”补到“渲染输入记录”。

## O-003 · 事件 payload 落账前脱敏与截断

日期：2026-12-03｜代码：`domain/redaction.py`、`infrastructure/persistence/postgres.py`、`infrastructure/persistence/in_memory.py`、`core/config.py`、`api/app.py`、`execution/daemon.py`｜来源：`reference-open-go-work.md` O-3

- `sanitize_event_payload` 在 `EventStore.append` 构造 `TaskEvent` 之前执行，因此写入方拿到的、状态机消费的与重放读回的是同一份已清洗 payload；运行态与重放态不会分叉。
- 覆盖 9 类形态：私钥整段、`sk-*`、`gh[pousr]_*`、`xox[abprs]-*`、`AKIA/ASIA*`、`LTAI*`、`Bearer <token>`（保留前缀）、`*_API_KEY / *_SECRET / *_TOKEN / password` 键值（保留键名）、`postgres|mysql|mongo|redis` 连接串口令（保留 scheme 与用户名）。命中替换为 `***REDACTED***`。
- 单条 payload 上限 `EVENT_PAYLOAD_MAX_BYTES`（默认 262144，最小 1024）；超限时截断最长的字符串叶子，字典键与列表长度保留，标记 `...[truncated: original N chars]`，结构无处可截时退化为按字节计。
- 清洗确定性且幂等：同一输入同一输出，规则与截断标记不再二次命中。`PostgresDatabase` / `InMemoryEventStore` 均可传 `max_payload_bytes`，API 与 daemon 从 `Settings` 透传。
- 新增 23 项单元用例与 1 项 PostgreSQL 用例（直查 `task_events.payload`，并断言写入返回值与重读值相等）。
- 测试在独立库 `aegisloop_o3` 上跑，避免与并行会话的 31 分钟单任务 soak 抢占主库：全量 `370 passed, 1 skipped`（新增前同一命令 `347 passed, 1 skipped`）；ruff 干净。
- 未做：审计表与 OTel span 属性的脱敏、历史事件回填（append-only 不允许原地改写）、按租户/按事件类型分档上限。

结论：O-003 成立。凭据在进入唯一事实来源之前就被清除，且清洗不改变事件结构、不影响既有基线哈希。


## P0-4 · 单任务 31 分钟长稳

日期：2026-12-03｜代码：`scripts/soak_single_task.py`

- 在独立库 `aegisloop_soak` 跑单任务 25 步 × 75 秒；task `99459dd5-33f5-424e-8f6b-bcaa160ef2fe`。
- 结果：`status=SUCCEEDED`、`wall_seconds=1880.9`（≥1800）、事件 28 条且 `1..28` 无缺口、25 条 `MODEL_RESULT_COMMITTED`、`tokens_used=15000`（25×600）、`tool_calls_used=0`。
- 证据：`docs/evidence/P0-4-single-30min.json`。该次运行早于 A2-001 合入，事件中无 `PROMPT_RENDERED`，不影响 P0-4 口径。
- 第一次尝试因共享库被并发集成测试 `TRUNCATE` 而中断；本次改用独立库，隔离后复跑成功。

结论：P0-4 成立。P0-0 至 P0-4 全部完成，D11–D12 可标记 VERIFIED。

## P1 RBAC-lite 核心（部分实现）

日期：2026-12-03｜代码：`security/authz.py`、`security/identity.py`、`security/kernel.py`、`security/provider.py`、`security/jwt.py`、`application/tasks.py`、`api/app.py`、`execution/daemon.py`、`execution/trigger_scheduler.py`

- 五角色 × 七动作固定矩阵，默认拒绝；跨租户、非属主、自批均拒绝；approver/auditor 可租户内跨属主读取。
- `TaskService` 在 create/read/cancel 上强制 PDP，拒绝映射 403；每次动作裁决写哈希链 `AuditEntry`。
- JWT `roles`、`AUTHZ_ROLE_MAP`、本地 owner、trigger operator 四条角色来源接通；`shadow` 生产启动拒绝。
- 新增 44 个 security 用例与 2 个 API 用例；全量 `417 passed, 1 skipped`；ruff 干净。
- 边界：`tool:call`、`artifact:read`、`approval:decide`、`audit:read` 尚未接线；`AUTHZ_DECISION` 任务事件未写；角色管理未做。详见 `docs/evidence/P1-RBAC.md`。

结论：RBAC-lite 的核心判定与任务入口已成立，仍未达到 ADR 0004 的全判定点验收，不能标记 P1 完成。

### P1 RBAC-lite 扩到工具与审批

日期：2026-12-03｜代码：`security/tool_access.py`、`application/approvals.py`、`execution/daemon.py`、`api/app.py`

- `ToolAccessController` 接 `Authorizer`：`tool:call` 先过 RBAC；viewer/auditor 的可见工具为空，直接调用抛 `AUTHZ_DENIED`；owner/operator 继续按 scope 过滤。
- `ApprovalService.decide` 接 `Authorizer`：`approval:decide` 先过 RBAC，拒绝写 `approval:decide` deny 审计后抛 `AUTHZ_DENIED`；创建者自批仍由原有四眼检查拒绝。
- 新增 3 项用例（tool 2、approval 1）；全量 `419 passed, 1 skipped`；ruff 干净。
- 边界：Artifact 读取与审计查询路由的 RBAC 尚未接；`AUTHZ_DECISION` 任务事件未写。

### P1 RBAC-lite 收口到五类判定点

日期：2026-12-03｜代码：`infrastructure/artifacts.py`、`api/dependencies.py`、`api/routes/governance.py`、`api/app.py`

- `ScopedArtifactStore.get` 接 `Authorizer`：`artifact:read` 先过 RBAC；approver 无该动作直接 `AUTHZ_DENIED`，viewer/auditor 按矩阵放行。
- `/v1/audit` 与 `/v1/audit/verify` 在原有 scope 后追加 `audit:read` 角色判定；viewer 即使有 scope 也 403。
- 新增 2 项用例（artifact 1、API 审计 1）；全量 `421 passed, 1 skipped`；ruff 干净。
- 仍缺：`AUTHZ_DECISION` 任务事件、角色管理、工具 allow 逐调用审计、shadow 审计。

### P1 RBAC-lite 剩余项收口

日期：2026-12-03｜代码：`security/authz.py`、`security/jwt.py`、`security/provider.py`、`application/tasks.py`、`application/approvals.py`、`security/tool_access.py`、`mcp/gateway.py`、`api/routes/authz.py`、`api/routes/governance.py`、`domain/enums.py`、`domain/reducer.py`、`api/schemas.py`

- `AUTHZ_DECISION` 任务事件：创建后、取消前、读取拒绝时写入；事件只推进 `last_event_seq`，不改变状态与 `state_hash`；成功读取不写，避免 SSE 轮询无限增长。
- 角色继承固定图；`AUTHZ_TENANT_ROLE_MAP` 按租户/主体追加授权，`*` 为全员；OIDC `groups`/`cognito:groups` 经 `AUTHZ_GROUP_ROLE_MAP` 并入 token 角色。
- `GET /v1/authz/me` 返回有效角色与动作；`GET /v1/authz/roles` 返回角色目录，仅 owner/auditor + `audit:read`。
- `shadow` 保留底层 `policy_allowed/policy_reason`：放行但审计写 deny，任务事件带 `shadow=true`。
- `McpGateway` 每次实际工具调用写 allow 审计；拒绝仍写 deny；shadow 下工具执行、审计写 deny。
- 修正 daemon 的 `ApprovalService` 未注入 `Authorizer`；trace API 的 `finished_at` 改为只认终态事件，避免 `AUTHZ_DECISION` 被误当完成。
- 新增 13 项用例（authz 8、JWT 1、gateway 2、API 2，含既有矩阵扩展与配置校验）；全量 `434 passed, 1 skipped`；ruff check/format 干净。
- 边界：角色 CRUD 与持久化授权表未做；OIDC group 只在 token 验证时映射；策略表达式、审批升级链未做。

结论：ADR 0004 列出的角色矩阵、五类判定点、`AUTHZ_DECISION`、shadow 审计与工具逐调用审计均已落地；RBAC-lite 可标记完成，剩余项属于完整 RBAC 范畴。

### P1 RBAC 持久化授权与角色 CRUD

日期：2026-12-03｜代码：`domain/roles.py`、`application/roles.py`、`infrastructure/persistence/grants.py`、`api/routes/authz.py`、`migrations/versions/0015_authz_grants.py`

- 新增 `authz_grants` 表，PG upsert + 内存实现；`RoleGrantService` 只允许同租户 owner 且有 `audit:read` 写入，未知角色 409、撤销不存在 404。
- `Authorizer.replace_tenant_role_map` 接受快照；服务 `refresh` 合并配置基线 + DB grants。API lifespan 启动刷新，写入后同进程刷新。
- 新增 6 项用例（unit 3、API 2、PG 1）；全量 `459 passed, 1 skipped`；ruff check 干净。
- 边界：多实例不自动感知 DB 变更；策略表达式与审批升级链未做。

## O-001 · 投递回执作为一等事件

日期：2026-12-03｜代码：`domain/delivery.py`、`application/delivery.py`、`infrastructure/persistence/delivery.py`、`infrastructure/persistence/outbox.py`、`application/outbox.py`、`migrations/versions/0012_delivery_receipts.py`｜来源：`reference-open-go-work.md` O-1

- `message_delivery` 表一条出站消息一行：`outbox_id`、`task_id`、`topic`、`status`、`attempts`、`attempted_at`、`delivered_at`、`last_error`、`in_reply_to`。
- 新增 `DELIVERY_ATTEMPTED` / `DELIVERY_FAILED` 事件，落在任务流内；reducer 只推进流位置，不改 `TaskState`。
- `OutboxDispatcher` 调用 sink 前记尝试，失败保持 pending 并记错误，成功才 confirm；`continue_on_error=True` 让同批其余消息继续投递；每次 attempt/delivered/failed 写审计，`verify_chain` 覆盖投递链。
- 新增 2 项单元 + 1 项 PostgreSQL 用例；单任务事件序列 `TASK_CREATED → DELIVERY_ATTEMPTED → DELIVERY_FAILED → DELIVERY_ATTEMPTED`，审计链 4 条全通过。当次全量 `447 passed, 1 skipped`。

结论：O-001 成立。投递从“调用了 sink”变成可追责的事件与回执行；边界是仍无真实 IM/webhook sink，回执只证明 sink 返回。

## O-002 · 计划级审批对象

日期：2026-12-03｜代码：`domain/plan.py`、`application/plans.py`、`infrastructure/persistence/plans.py`、`api/routes/plans.py`、`migrations/versions/0013_plan_requests.py`、`0014_event_stream_widen.py`｜来源：`reference-open-go-work.md` O-2

- `PlanProposal` / `PlanStatus` + `plan_requests` 表；计划事件 `PLAN_PROPOSED` / `PLAN_APPROVED` / `PLAN_REJECTED` 写入 `task_events` 的 `plan:<id>` 流，`0014` 把流键扩到 64 字符。
- `PlanService` 负责提出、查询、批准/拒绝与超时 sweep；审批人必须非创建人且有 `approvals:decide`；批准后控制面建一个普通 Task（`client_request_id=plan-<id>`），计划进 `DISPATCHED` 并回填 task id 与状态。
- API `POST /v1/plans`、`GET /v1/plans/{id}`、`POST /v1/plans/{id}/decision`；daemon 接计划 sweeper，默认 TTL 900 秒，`PLAN_APPROVAL_TTL_SECONDS` 可覆盖。
- 新增 3 项单元 + 1 项 API + 2 项 PostgreSQL 用例；当次全量 `447 passed, 1 skipped`。

结论：O-002 成立。审批从工具级扩到计划级（批准“做哪几件事”）；边界是不拆多任务 DAG、无计划完成事件与 Web 审批卡。

## O-004 · 工作区三流目录约定

日期：2026-12-03｜代码：`infrastructure/tools/files.py`、`core/config.py`、`execution/daemon.py`｜来源：`reference-open-go-work.md` O-4

- `FileTools(workspace_layout=True)` 启动创建 `uploads/`、`deliver/`、`tmp/`、`repos/` 四区且不删除已有内容；读/搜限四区，写/改限 `deliver/` 与 `tmp/`，`uploads/`/`repos/` 只读。
- `search_files` 布局模式默认只搜 `uploads/`；越区写入返回 `read_only_zone` / `zone_required`，不再笼统 `out_of_root`。
- daemon 由 `FILE_TOOL_WORKSPACE_LAYOUT`（默认 true）启用；旧测试显式 `False` 保持兼容。
- 新增 11 项用例（含原 symlink/越界/大小用例保持绿）；当次全量 `447 passed, 1 skipped`。

结论：O-004 成立。文件工具从“根内自由读写”变为按语义分区；边界是 `repos/` 未接 git hooks，目录语义只是工具层约束。

## P1-DEEPEVAL · 语义评分器（可选依赖）

日期：2026-12-03｜代码：`benchmark/graders/{dataset,deepeval,run,types}.py`、`benchmark/cases/semantic.json`｜ADR：[0005](adr/0005-deepeval-grader.md)

- 评分边界独立在 `benchmark/graders/`，生产 API/worker/TaskRunner 不 import `deepeval`；单测用子进程断言 `aegisloop.execution` 未被加载。
- `semantic.json` 固定 20 个 case，`cases_checksum` 写入 manifest；`DeepEvalJudge` 注入固定 metric 与 provider/model/temperature，缺依赖抛 `JUDGE_UNAVAILABLE` 而不是 0 分。
- `run_semantic_suite` 三态 `SCORED` / `JUDGE_UNSTABLE` / `GRADER_ERROR`，`mean_score` 只覆盖 `SCORED`；`samples>1` 按 `unstable_threshold` 判定漂移且不计均值；每 case 存 prompt/response 哈希、token 与延迟。
- 新增 6 项用例（20 case 与 checksum 稳定、judge 异常全记失败且均值 None、0.2/0.9 判不稳定、哈希可追溯、缺依赖、导入隔离）。

结论：P1-DEEPEVAL 成立（fake judge 路径）。真实 metric 需 `pip install -e '.[grader]'` 并由 runner 注入；未跑真实 judge，故只算“评分口径与隔离”完成，不算“质量数据”完成。

## AUDIT-001 · 文档与实现一致性复核

日期：2026-12-03｜范围：`docs/`、两个 README、技术方案与验证记录

- 以代码与测试为准复核文档口径：迁移链到 `0015`；API 实际注册 8 个 router（health、tasks、approvals、governance、benchmarks、triggers、plans、authz）；`benchmark/graders/` 与 `semantic.json` 存在；`authz_grants` 表与角色 CRUD 路由存在。
- 修正的失真：`verification-log` 索引只到 D10-002（补 23 行）；A2-001 被两个会话各写一条（合并为一条并保留 bug 修复与两套用例计数）；缺 O-001/O-002/O-004/P1-DEEPEVAL 四条记录（补齐）。
- 修正的失真：README 能力表仍称“角色 CRUD、持久化授权表未做”，且缺投递回执、计划审批、分区目录、payload 脱敏、语义评分五行；API 表缺 `/stream`、`/trace`、审批、触发器、计划、authz 六类端点；项目结构缺 `harness/`、`mcp/`、`web/`、`demo/`、`scripts/`、`benchmark/graders/`。
- 修正的失真：英文 README 能力表仍停在 9 行且称“远程 MCP 未实现”（K3-002 已完成）；技术方案 §25 仍称“角色 CRUD、持久化授权表不在范围”（已由 `0015` 与 `/v1/authz/grants` 落地），且缺少 O-1/O-2/O-4/O-3 的母本段落（新增第二十六节）。
- 修正的失真：执行手册阶段总览停在 D10；环境文档把模型接入口径写成 `DEEPSEEK_API_KEY`/`ANTHROPIC_API_KEY`（实际是 `LLM_API_KEY` 的 OpenAI 兼容中转）。
- 复核命令与结果（独立库 `aegisloop_o3`，迁移到 `0015`）：

```
URL="postgresql+asyncpg://postgres@/aegisloop_o3?host=$PWD/.dev/pgdata"
AEGISLOOP_TEST_DATABASE_URL="$URL" AEGISLOOP_DATABASE_URL="$URL" \
  PYTHONPATH=src .venv/bin/python -m pytest -o addopts="" -q
# 459 passed, 1 skipped in 23.96s
```

结论：AUDIT-001 通过。文档与代码在阶段状态、迁移链、路由、能力边界四处对齐；未发现“文档宣称已完成但代码缺失”的条目，反向缺失（代码已完成但文档未记）已按上表补齐。


### 规模化项评估：E2B / PTC / K2 剩余 / K3 真多机

日期：2026-12-03｜文档：`docs/evidence/scale-up-assessment.md`

- E2B：无密钥、无出口策略、无 provider 接口，暂缓；先建能力协商协议，失败拒绝执行。
- PTC：无沙箱时等于 RCE，继续排在 E2B 之后。
- K2：事件触发器需持久化游标与 exactly-once 去重；审批升级需第二审批人、升级事件与通知 sink，均未实现。
- K3：单机环境无法做真两机三 Worker，不伪造结果；保留 K3-003 本地两进程模拟作为替代证据。
- 结论：本轮代码项以 O-1/O-2/O-4、DeepEval、RBAC 持久化收口；其余按门槛暂缓。


## M-001 · 长期记忆运行时接线

日期：2026-12-03｜范围：`memory/`、`application/memory.py`、`execution/runner.py`、`api/routes/memories.py`、迁移 `0016`

- 复核起点：`PostgresMemoryStore` 只出现在测试；`ContextBuilder.build(memory=...)` 无生产调用；嵌入固定 8 维。D6 的“记忆已验证”只覆盖存储与生命周期。
- 落地：每步按 `goal` 召回并先写 `MEMORY_RECALLED`（含实际注入文本、id、sha256），`PROMPT_RENDERED` 带 `memory` 摘要；`TASK_SUCCEEDED` 后按 `goal + final answer` 写一条 episodic，`(task, seq, kind)` 先查后写；嵌入失败记 `memory_unavailable` 并继续任务；`GET/DELETE /v1/memories` 只作用于本人。
- 嵌入：`hash-v1` 确定性词法（默认，不声称语义）；`openai` 走兼容 `/embeddings`，要求真实密钥；迁移把 `vector(8)` 放宽并记录 `embedding_model` / `embedding_dim`，旧行 `legacy-8` 不参与新召回。
- 关键不变量：重放读 `MEMORY_RECALLED` 的事件内容，不重新查库；注入前脱敏与事件落账同源，避免 prompt 与事件分叉。
- 验证命令与结果（本地 `aegisloop`，迁移到 `0016`）：

```
URL="postgresql+asyncpg://postgres@/aegisloop?host=$PWD/.dev/pgdata"
AEGISLOOP_TEST_DATABASE_URL="$URL" PYTHONPATH=src \
  .venv/bin/python -m pytest -o addopts="" -q
# 472 passed, 1 skipped in 24.91s
```

- 新增用例：`test_memory_runtime.py`（3）、`test_memory_api.py`（1）、`test_embeddings.py`（2）；证据 `docs/evidence/M-001.md`。
- 边界：默认词法相似度不等于语义质量；无向量索引、无嵌入成本计量；模型没有 `remember` 工具，记忆只由控制面派生。


## O-006 · Harness digest 注册表

日期：2026-12-03｜范围：`harness/digest.py`、`benchmark/runners/matrix.py`、`execute.py`、`live_agent.py`

- 复核起点：矩阵只写 `harness_version` 字符串；H2 计划声明 memory/skills/artifact，执行器未读取（见 `benchmark-agent-audit.md`）。
- 落地：`harness_digest()` 对 `harness/*.py` 按相对路径做 SHA-256；`HARNESS_CAPABILITIES` 固化 h1/h2；矩阵每条 run、顶层计划块、`execute` 结果与报告、`live_agent` 记录与汇总均写 digest；声明能力与注册表不一致时生成计划即失败。
- 验证：`test_harness_digest.py`（4）、`test_benchmark_matrix.py`（3）；重新生成 `benchmark/results/matrix-plan.json`，96 条 run 均带 digest。
- 边界：digest 证明“同一份 harness 源码”，不证明同一构建产物；不写入任务事件，也不替代 `HARNESS_VERSION_MISMATCH`。

## B-001 · 矩阵统计口径（第一刀）

日期：2026-12-03｜范围：`benchmark/runners/aggregate.py`、`execute.py`、`live_agent.py`

- 复核起点：矩阵只有计划，没有 repeat、cell、P50/P95、tokens/成本与失败分类；live 路径只按 case 合并，重复跑会互相覆盖。
- 落地：新增 `aggregate.py`，按 `case × model × harness` 聚合 n/状态/均分/P50/P95/tokens/cost/失败分类/run_ids；`execute.py` 与 `live_agent.py` 均支持 `--repeat`，记录墙钟延迟、usage、`quota_blocked`、`failure_kind`；报告保留每条 run 的 `run_id` 与 `raw_result_path`。
- 口径：`mean_score` 排除额度墙；缺 usage 时 `tokens`/`cost_usd` 为 `null`，不写 0；P50/P95 用 nearest-rank。
- 验证命令与结果：

```
PYTHONPATH=".:src" .venv/bin/python -m benchmark.runners.execute --repeat 3
# runs=96 cells=32 completed=96 mean_score=1.0

URL="postgresql+asyncpg://postgres@/aegisloop?host=$PWD/.dev/pgdata"
AEGISLOOP_TEST_DATABASE_URL="$URL" PYTHONPATH=src \
  .venv/bin/python -m pytest -o addopts="" -q
# 479 passed, 1 skipped in ~24.5s
```

- 新增用例：`test_benchmark_aggregate.py`（5）、`test_benchmark_live.py`（1）、`test_benchmark_runner.py` 增 1；证据 `docs/evidence/B-001.md`。
- 边界：96 组全绿来自确定性 FakeModel，不能当模型质量；H2 仍是提示词差异，第二/三刀未启动；真实模型未重跑。

## B-001 · H2 真实化（第二刀）

日期：2026-12-03｜范围：`benchmark/runners/live_agent.py`、`tests/unit/test_benchmark_live.py`、`tests/unit/test_live_agent.py`

- 复核起点：H1/H2 只差两句提示词；记忆/技能/审批是假 handler；`read_large_dataset` 永远返回 artifact_uri。
- 落地：`features` 驱动工具裁剪、`ContextBuilder`、`MemoryService` 召回、`SkillSelector` 选择、Artifact 外置分叉与高风险审批事件；评分改看 `MEMORY_RECALLED`/`SKILL_SELECTED`/`APPROVAL_REQUESTED`。
- 验证命令与结果：

```
PYTHONPATH=src .venv/bin/python -m pytest -o addopts="" -q tests/unit/test_benchmark_live.py tests/unit/test_live_agent.py
# 9 passed

URL="postgresql+asyncpg://postgres@/aegisloop?host=$PWD/.dev/pgdata"
AEGISLOOP_TEST_DATABASE_URL="$URL" PYTHONPATH=src \
  .venv/bin/python -m pytest -o addopts="" -q
# 483 passed, 1 skipped in ~23.5s
```

- 新增用例：`test_benchmark_live.py` +4（记忆、技能、审批、Artifact）；`test_live_agent.py` 的未暴露工具期望改为 0.5。
- 边界：脚本化模型只证明能力开关产生事件与评分差异，不证明真实模型收益；`write_memory` 仍是合成工具；`live_agent` 仍非 `TaskRunner`。

## B-001 · 基准复用 TaskRunner（第三刀）

日期：2026-12-03｜范围：`src/aegisloop/execution/runner.py`、`benchmark/runners/live_agent.py`、`docs/adr/0007-single-execution-path.md`

- 复核起点：`live_agent` 有自己的 `for` 循环与审批续跑，事件提交、租约和终态没有复用生产 `TaskRunner`；报告只能证明基准循环正确。
- 落地：`TaskRunner` 新增可注入 `event_store` / `attempt_queue`，二者同时提供时 `_load` 直读事件流、`_commit` 走 `FencedEventStore`，不建 PostgreSQL session、不调 projector；PostgreSQL 路径不变。`live_agent.run_case` 改为用内存端口构造真实 `TaskRunner`，删除平行循环；审批通过 `_BenchmarkApprovalResumer.resume` 写 `APPROVAL_DECIDED` 并 enqueue；未知工具先提 `TOOL_RESULT_COMMITTED` 再失败；artifact URI 递归提取。
- 验证命令与结果：

```
PYTHONPATH=src .venv/bin/python -m pytest -o addopts="" -q \
  tests/unit/test_benchmark_live.py tests/unit/test_live_agent.py
# 10 passed

URL="postgresql+asyncpg://postgres@/aegisloop?host=$PWD/.dev/pgdata"
AEGISLOOP_TEST_DATABASE_URL="$URL" PYTHONPATH=src \
  .venv/bin/python -m pytest -o addopts="" -q
# 483 passed, 1 skipped in 23.92s

PYTHONPATH=".:src" .venv/bin/python -m benchmark.runners.execute --repeat 3
# 96 runs / 32 cells / completed 96 / mean_score=1.0
```

- 脚本化对照：preference 0.5/1.0、skill 0.5/1.0、approval 0.5/1.0、large 0.333/1.0、conflicting 0/1.0（H1/H2）。
- 新增决策：`docs/adr/0007-single-execution-path.md`。证据 `docs/evidence/B-001.md`。
- 边界：注入模式没有 PostgreSQL projector 与 `meter_events` 落库，`state_hash` 只证明 reducer 重建一致；审批人仍是脚本化第二身份；`write_memory` 仍是合成工具；`execute.py` 的 FakeModel 校准路径不是运行时证据。

## O-007 · 成本与上下文三指标

日期：2026-12-03｜范围：`domain/usage.py`、`benchmark/runners/live_agent.py`、`aggregate.py`、`matrix.py`、`scripts/check_provider.py`

- 复核起点：报告有 token/成本，但没有缓存命中率、上下文占用和单条探活；同分时无法解释成本差异。
- 落地：`normalize_usage` 仅在提供商返回 `cached_tokens` 时保留 `cached_input_tokens`；live 每条 run 记录 `cache_hit_rate`、`prompt_chars`、`context_window_chars`、`context_occupancy`；cell 加权缓存命中、取最大上下文占用；报告顶层加 `probe`；矩阵计划声明三字段来源；`check_provider.py` 输出缓存命中率。
- 验证命令与结果：

```
PYTHONPATH=src .venv/bin/python -m pytest -o addopts="" -q \
  tests/unit/test_usage.py tests/unit/test_benchmark_aggregate.py \
  tests/unit/test_benchmark_live.py tests/unit/test_live_agent.py tests/unit/test_benchmark_matrix.py
# 23 passed

URL="postgresql+asyncpg://postgres@/aegisloop?host=$PWD/.dev/pgdata"
AEGISLOOP_TEST_DATABASE_URL="$URL" PYTHONPATH=src \
  .venv/bin/python -m pytest -o addopts="" -q
# 488 passed, 1 skipped in 24.44s
```

- 证据 `docs/evidence/O-007.md`；矩阵计划重新生成，`plan_digest=b80ebcf063c55e07323e939f09f56b4fcf69a1e73ba6db826058c9fcd3bb5f80`。
- 边界：FakeModel 无 usage/prompt，校准报告三项为 `null`；上下文占用是 4 chars/token 粗估；缓存率依赖提供商字段。

## K2-3 · 审批升级与通知 sink

日期：2026-12-03｜范围：`domain/approval.py`、`domain/enums.py`、`domain/reducer.py`、`application/approvals.py`、`execution/approval_sweeper.py`、`application/notifications.py`、`execution/daemon.py`、`api/app.py`

- 复核起点：审批有 TTL 与过期关任务，但过半不升级、通知没有真实 sink，daemon 的 outbox handler 是空实现。
- 落地：`Approval`/`approvals` 加 `escalated_to`、`escalated_at` 与迁移 `0017`；新增 `APPROVAL_ESCALATED` 记账事件；sweeper 在 TTL 过半从同租户 `authz_grants` 选 `approval:decide` 主体并排除申请人；请求/决定/升级/过期写 outbox；`WebhookNotifier` 替换空 handler，未配置 URL 时消息保持 pending 并记失败回执。
- 验证命令与结果：

```
PYTHONPATH=src .venv/bin/python -m pytest -o addopts="" -q \
  tests/unit/test_notifications.py tests/unit/test_approval_notifications.py
# 7 passed

URL="postgresql+asyncpg://postgres@/aegisloop?host=$PWD/.dev/pgdata"
AEGISLOOP_TEST_DATABASE_URL="$URL" PYTHONPATH=src \
  .venv/bin/python -m pytest -o addopts="" -q \
  tests/integration/test_approval.py tests/integration/test_approval_sweeper.py \
  tests/integration/test_approval_harness.py tests/integration/test_approval_escalation.py
# 17 passed

AEGISLOOP_TEST_DATABASE_URL="$URL" PYTHONPATH=src \
  .venv/bin/python -m pytest -o addopts="" -q
# 497 passed, 1 skipped in 25.03s

AEGISLOOP_DATABASE_URL="$URL" PYTHONPATH=src .venv/bin/alembic upgrade head
# 0016_memory_embedding -> 0017_approval_escalation
```

- 证据 `docs/evidence/K2-3.md`；技术方案第三十三节。
- 边界：到期终态沿用 `FAILED` + `APPROVAL_EXPIRED`，未新增任务状态；审批落库与 outbox 入队仍是两个事务；webhook 只验证 2xx，无签名/退避/死信；110 秒热审批预设未做。

## S-001 · 审计与 OTel span 脱敏

日期：2026-12-03｜范围：`domain/redaction.py`、`domain/audit.py`、`infrastructure/persistence/governance.py`、`observability/telemetry.py`、`harness/dispatcher.py`、`execution/runner.py`

- 复核起点：O-3 只清洗事件 payload；`audit_log.reason` 与 `aegisloop.action/tool/command` 仍会原样落库或导出。
- 落地：`redact_attribute`/`set_redacted_attribute` 复用同一套 9 类规则；两个 `AuditStore.append` 在算哈希前清洗 `reason`，所以哈希覆盖清洗后内容；所有 span 属性改走统一入口，`src/aegisloop` 内无裸 `set_attribute`。
- 验证命令与结果：

```
PYTHONPATH=src .venv/bin/python -m pytest -o addopts="" -q \
  tests/unit/test_audit_redaction.py tests/unit/test_span_redaction.py \
  tests/unit/test_event_redaction.py tests/unit/test_telemetry.py
# 29 passed

URL="postgresql+asyncpg://postgres@/aegisloop?host=$PWD/.dev/pgdata"
AEGISLOOP_TEST_DATABASE_URL="$URL" PYTHONPATH=src \
  .venv/bin/python -m pytest -o addopts="" -q tests/integration/test_audit_redaction_pg.py
# 1 passed

AEGISLOOP_TEST_DATABASE_URL="$URL" PYTHONPATH=src \
  .venv/bin/python -m pytest -o addopts="" -q
# 502 passed, 1 skipped in 24.52s
```

- 证据 `docs/evidence/S-001.md`；技术方案第三十四节；O-003 边界已回填说明。
- 边界：只清洗审计 `reason` 与 span 字符串属性；metrics attribute 未统一清洗；历史 `audit_log`/已导出 trace 不回填；规则仍是识别式，不是熵检测。

## A-003 · 准入 429 与主动压测

日期：2026-12-03｜范围：`core/config.py`、`api/app.py`、`scripts/load_admission.py`

- 起点：429 只有 `detail`，客户端无重试节奏；`docs/load-two-workers.json` 是全成功报告，不是拒绝率证据。
- 落地：`Settings.admission_retry_after_seconds` 默认 5 且校验为正；`QueueSaturated` 返回 `Retry-After` 与结构化 body；新增隔离库压测脚本。
- 隔离库 `aegisloop_a003`：80 请求 / 并发 8 / 闸 4，4 准入、76 拒绝、拒绝率 95%，取消后 0.057 秒恢复，报告 `docs/load-admission.json`。
- 验证命令与结果：

```
PYTHONPATH=src .venv/bin/python -m pytest -o addopts="" -q \
  tests/integration/test_backpressure_api.py tests/unit/test_admission_backpressure.py
# 4 passed

URL="postgresql+asyncpg://postgres@/aegisloop?host=$PWD/.dev/pgdata"
AEGISLOOP_TEST_DATABASE_URL="$URL" PYTHONPATH=src \
  .venv/bin/python -m pytest -o addopts="" -q
# 503 passed, 1 skipped in 24.03s
```

- 证据 `docs/evidence/A-003.md`；技术方案第三十五节。
- 边界：压测走进程内 ASGITransport，不含真实网络与多进程；只覆盖 `QUEUE_SATURATED`，`QuotaExceeded` 未加 `Retry-After`。

## U-001 · 事件唤醒 SSE 与控制台真实数据

日期：2026-12-03｜范围：`infrastructure/streaming.py`、`api/routes/tasks.py`、`api/routes/plans.py`、`api/routes/benchmarks.py`、`web/console.html`

- 起点：SSE 每 0.5 秒查库；计划/用量/基准页是静态样例；`GET /v1/benchmark-runs` 不存在。
- 落地：内存事件提交后 publish；PostgreSQL 迁移 `0018` 建 `task_events_notify` 触发器发 `pg_notify`；SSE 有 listener 时等待通知，无 listener 回退 0.5 秒，15 秒 keep-alive。新增 `GET /v1/plans`（按租户/角色过滤）、`GET /v1/benchmark-runs` 与详情（只读报告文件）；控制台三页接真实 API，任务页用 Bearer + `ReadableStream` + 断线重连渲染 SSE。
- 真实联调：任务 `4b14c780-f194-4e5e-ad9c-42ec7fdd36f2` 在 0.5 秒内收到 4 帧；计划 `63b23a51-7066-4eef-ab03-448c9f0235ae`、真实用量 ledger、`dev-run` 96/96 / 32 cells 均上屏；直接任务 URL 修复为可读。
- 验证命令与结果：

```
PYTHONPATH=src .venv/bin/python -m pytest -o addopts="" -q \
  tests/unit/test_sse_stream.py tests/unit/test_plan_approval.py \
  tests/unit/test_benchmark_reports.py tests/integration/test_event_notify_pg.py \
  tests/integration/test_console_data_api.py
# all passed

URL="postgresql+asyncpg://postgres@/aegisloop?host=$PWD/.dev/pgdata"
AEGISLOOP_TEST_DATABASE_URL="$URL" PYTHONPATH=src \
  .venv/bin/python -m pytest -o addopts="" -q
# 509 passed, 1 skipped in 25.00s

AEGISLOOP_DATABASE_URL="$URL" PYTHONPATH=src .venv/bin/alembic upgrade head
# 0017_approval_escalation -> 0018_event_notify
```

- 证据 `docs/evidence/U-001.md`；技术方案第三十六节。
- 边界：LISTEN 断线不自动重连；多 watcher 有 `Event.clear` 竞争；通知丢失最坏等 15 秒；计划页只读；`POST /v1/benchmark-runs` 仍 501。

## O-005 · 技能四类元数据与三态路由

日期：2026-12-03｜范围：`skills/manifest.py`、`skills/loader.py`、`skills/roster.py`、`core/config.py`、`execution/daemon.py`、`execution/runner.py`

- 起点：技能只有 BM25 一条概率路径，点名与常驻没有确定性保证。
- 落地：manifest 增 `kind` 与 `routing`（`pinned|keyword|always_on`，默认 keyword）；`#id` 点名必选，未知点名抛 `SkillNotFound` 并记 `SKILL_NOT_FOUND`；只有 keyword 进 BM25；`always_on` 按正文 `chars/4` 估算累加，受 `SKILL_ALWAYS_ON_TOKEN_BUDGET`（默认 400）限制；`skill_selected` 增 `channel/kind/context_tokens`。
- 验证命令与结果：

```
PYTHONPATH=src .venv/bin/python -m pytest -o addopts="" -q \
  tests/unit/test_skill_routing.py tests/unit/test_skill_roster.py \
  tests/unit/test_skill_bm25.py tests/unit/test_skill_manifest.py \
  tests/unit/test_skill_fixture.py
# 25 passed

URL="postgresql+asyncpg://postgres@/aegisloop?host=$PWD/.dev/pgdata"
AEGISLOOP_TEST_DATABASE_URL="$URL" PYTHONPATH=src \
  .venv/bin/python -m pytest -o addopts="" -q
# 517 passed, 1 skipped in 26.06s
```

- 证据 `docs/evidence/O-005.md`；技术方案第三十七节。
- 边界：四类资产只有 `kind` 元数据，斜杠命令与 hooks 未做；token 是估算；只认 `#id`，未知点名让任务失败。

## U-001 加固 · 独立 SSE 订阅与 LISTEN 重连

日期：2026-12-03｜范围：`infrastructure/streaming.py`、`api/routes/tasks.py`

- 起点：同一任务的多个 SSE watcher 共享一个 `asyncio.Event`，先醒者 `clear` 会让另一个饿死；LISTEN 连接断开后没有重建。
- 落地：每个 watcher 调 `subscribe(task_id)` 拿到独立 `StreamSubscription`；SSE 在首次读事件前订阅，退出时 `close`。PostgreSQL supervisor 每 0.5 秒检查连接，断线后指数退避重连（0.5→8 秒），重连成功唤醒全部订阅，流从 `task_events` 重读游标，不依赖丢失的 NOTIFY。
- 验证命令与结果：

```
PYTHONPATH=src .venv/bin/python -m pytest -o addopts="" -q tests/unit/test_sse_stream.py
# 5 passed

URL="postgresql+asyncpg://postgres@/aegisloop?host=$PWD/.dev/pgdata"
AEGISLOOP_TEST_DATABASE_URL="$URL" PYTHONPATH=src \
  .venv/bin/python -m pytest -o addopts="" -q tests/integration/test_event_notify_pg.py
# 2 passed (含手动关闭 LISTEN 连接后的自动重连)

AEGISLOOP_TEST_DATABASE_URL="$URL" PYTHONPATH=src \
  .venv/bin/python -m pytest -o addopts="" -q
# 517 passed, 1 skipped in 26.06s
```

- 真实服务复跑任务 `0a35c51d-01ae-43de-baa3-2f9352e1caca`：开流后 0.4 秒取消，收到 4 帧。
- 边界：断线窗口内的 NOTIFY 仍会丢，靠重读兜底；重连检测是 0.5 秒轮询，非零延迟。

## U-001 补口 · 基准报告批次切换

日期：2026-12-03｜范围：`web/console.html`

- 起点：基准页把 `S.benchRuns[0]` 写死，列表接口返回多份报告也只能看到最新一份。
- 落地：新增 `S.benchRunId` 与 `loadBenchReport(runId)`；顶部 `.seg` 列出全部批次，点击 `data-act="bench-run"` 重读 `GET /v1/benchmark-runs/{id}` 并刷新 cells；读取失败保留当前报告并提示。
- 验证：

```
# 抽取最后一个 <script> 后做语法检查
node --check /tmp/console.js
# 通过

curl -s -H "Authorization: Bearer local-dev-token" \
  http://127.0.0.1:8000/v1/benchmark-runs
# 返回 dev-run、matrix-report 两份；详情均含 runs_total 与 cells
```

- 边界：只切换报告，不做跨报告对比，也不提供重新跑批。

## B-001 补口 · 配额墙短路与空均值

日期：2026-12-03｜范围：`benchmark/runners/live_agent.py`、`benchmark/runners/aggregate.py`

- 起点：免费模型额度耗尽时，`live_agent` 仍会对每个 case 重试 3 次，把同一个账户级 429 重复到 8/96 次；全被配额阻塞时报告 `mean_score=0`，把“没计分”误写成“零分”。
- 落地：首个 `quota_blocked` 后停止后续 case，结果顶层记 `aborted_reason=quota`，进程退 2；`build_report` 把 `aborted_reason` 带进报告，`scored=0` 时 `mean_score=null`，`planned_unexecuted` 反映未跑数量。
- 验证：

```bash
PYTHONPATH=src .venv/bin/python -m pytest -o addopts="" -q tests/unit/test_benchmark_aggregate.py
# 8 passed

PYTHONPATH=src:. .venv/bin/python -m benchmark.runners.live_agent \
  --model coding-glm-5.3-free --cases preference-recall,skill-selection \
  --dir /tmp/quota-smoke-live --matrix-report /tmp/quota-smoke-live-matrix.json
# r1 FAILED skill-selection ... -> stopped after skill-selection
# exit=2；报告 runs_total=1 / planned_total=2 / quota_blocked=1 / scored=0 / mean_score=null
```

- 边界：短路只按 `quota_blocked` 判定，provider 的 400/鉴权失败不触发；一次配额墙仍会消耗首个 case 已发出的调用。

## H2 补口 · 记忆写入改为终态提案

日期：2026-12-03｜范围：`benchmark/runners/live_agent.py`、`application/memory.py`

- 起点：H2 的 `write_memory` 返回硬编码 `{"stored": true, "superseded": true}`，冲突 case 只证明模型调用了工具名，不证明真实写入或 lineage。
- 落地：按 ADR 0008，H2 的 handler 只把 `content` 与调用时的 `last_event_seq` 排入提案队列，返回 `queued/commit_at=task_terminal`；任务到达 `TASK_SUCCEEDED` 后才用真实 `MemoryService.remember_episodic` 提交，`supersedes` 指向当前 active episodic 记录。失败/取消不提交。`remember_episodic` 新增可选 `supersedes`，默认行为不变。
- 评分：`conflicting-fact-update` 从“召回 + 调 write_memory”改为“召回 + 提案 + 真实写入”三项；结果带 `memory_write_mode=terminal_proposal`、`memory_write_ids`、`memory_supersedes`。
- 验证：

```bash
PYTHONPATH=src .venv/bin/python -m pytest -o addopts="" -q tests/unit/test_benchmark_live.py
# 8 passed（含成功提交 lineage、失败丢弃两条）

URL="postgresql+asyncpg://postgres@/aegisloop?host=$PWD/.dev/pgdata"
AEGISLOOP_TEST_DATABASE_URL="$URL" PYTHONPATH=src \
  .venv/bin/python -m pytest -o addopts="" -q
# 520 passed, 1 skipped in 27.31s
```

- 边界：提案只在 benchmark 内，生产 MCP 仍不暴露 `write_memory`；`event_seq` 是调用时观察到的流位置，不是工具结果事件；真实模型未因此重跑。

## 主流程补口 · 默认步数覆盖 30 分钟任务

日期：2026-12-03｜范围：`core/config.py`

- 问题：生产 worker 的 `worker_max_steps` 默认 12，单任务 31 分钟证据靠脚本显式传 25 步，默认部署反而可能在 12 步就 `STEP_LIMIT_REACHED`。
- 改动：默认提升到 40 步，任务级 token/tool 预算仍先拦截；新增校验 `worker_max_steps >= 1`；`.env.example` 与 `docs/environment.md` 同步。
- 验证：

```bash
PYTHONPATH=src .venv/bin/python -m pytest -o addopts="" -q tests/unit/test_config_long_tasks.py
# 2 passed

URL="postgresql+asyncpg://postgres@/aegisloop?host=$PWD/.dev/pgdata"
AEGISLOOP_TEST_DATABASE_URL="$URL" PYTHONPATH=src \
  .venv/bin/python -m pytest -o addopts="" -q
# 522 passed, 1 skipped in 25.87s
```

- 边界：40 步是步数上限，不保证墙钟；实际 30 分钟仍取决于单步模型/工具耗时。`step_timeout_seconds` 仍未在 runner 内强制执行，长单步只靠租约心跳保活。

## 主流程补口 · 长任务中点 SIGKILL 恢复

日期：2026-12-03｜范围：`demo/scenario.py`、`demo/worker.py`、`demo/external_kill.py`

- 问题：短任务 SIGKILL 恢复（D10-002）和 31 分钟不间断长任务（P0-4）都有证据，但“多步长任务执行到一半被杀再恢复”没有组合证据。
- 改动：脚本模型支持 `total_steps > 3`，前两步仍为 `search_documents`/`write_report`，中间插入 `continue`；worker 新增 `--max-model-steps`；外部 kill 演示新增 `steps`/`pause_after`，预算随步数放大。
- 验证：25 步任务在 7 条事件后 `SIGKILL`，7 秒后 reap，再起 worker；最终 30 条事件无缺口，`state_hash` 与同配置参考任务一致，进程退出码 -9。

```bash
URL="postgresql+asyncpg://postgres@/aegisloop?host=$PWD/.dev/pgdata"
AEGISLOOP_TEST_DATABASE_URL="$URL" PYTHONPATH=src \
  .venv/bin/python -m pytest -o addopts="" -q tests/integration/test_external_kill.py
# 2 passed in 17.21s

AEGISLOOP_TEST_DATABASE_URL="$URL" PYTHONPATH=src \
  .venv/bin/python -m pytest -o addopts="" -q
# 523 passed, 1 skipped in 36.19s
```

- 边界：25 步是“长任务形态”，不是 31 分钟墙钟；墙钟由 P0-4 单独证明。kill 后等待 7 秒是租约过期时间，不是生产默认 60 秒的完整复现。

## 主流程补口 · 单步超时真正生效

日期：2026-12-03｜范围：`src/aegisloop/execution/runner.py`、`src/aegisloop/core/config.py`

- 问题：`STEP_TIMEOUT_SECONDS` 只在配置里，runner 从未使用；模型或工具卡死时 worker 槽位只能靠租约心跳保活，任务不会结束。
- 改动：runner 对每次模型调用、每次工具调用各套一层 `asyncio.timeout`，默认 300s；daemon 从配置注入。模型超时提交 `STEP_TIMEOUT`，工具超时提交 `RECONCILE_REQUIRED`（远端是否执行未知，不伪造结果）。
- 口径：超时与租约解耦，长步骤由心跳续租；真实 provider 下要求 `STEP_TIMEOUT_SECONDS > LLM_TIMEOUT_SECONDS`，fake provider 不受限，保留两机压测的 `STEP_TIMEOUT_SECONDS=5`。
- 验证：新增模型永久阻塞、工具永久阻塞两条集成用例；全套 `527 passed, 1 skipped in 36.23s`。

```bash
URL="postgresql+asyncpg://postgres@/aegisloop?host=$PWD/.dev/pgdata"
AEGISLOOP_TEST_DATABASE_URL="$URL" PYTHONPATH=src \
  .venv/bin/python -m pytest -o addopts="" -q
# 527 passed, 1 skipped in 36.23s
```

- 边界：工具调用被取消不等于远端一定没执行，因此按 `RECONCILE_REQUIRED` 结束，不做自动重试。

## 真实模型复测 · 账户级免费额度仍然耗尽

日期：2026-12-03｜入口：`make check-provider`

- `make check-provider` 仍返回 HTTP 429：`free quota exhausted`，模型 `coding-glm-5.3-free`。
- 改用 `coding-glm-5.4-free`、`coding-glm-5.3-flash-free`、`coding-kimi-k3-free` 逐个探测，全部同一个账户级 429；不是单个模型限流。
- `GET /v1/models` 可用（658 个模型），说明网络和密钥有效；阻塞在免费额度，不在连通性。
- 本机没有 Ollama / llama-server，也没有本地模型可替代。
- 结论：真实模型的质量/成本/延迟数据仍无法产生；96 组矩阵继续只作为 FakeModel 校准数据，不能对外宣称模型排名。需要充值、切付费模型或换一个可用 provider 才能继续。

## 付费模型探针 · 通道可用但 case 失败

日期：2026-12-03｜入口：`make check-provider`、`benchmark/runners/live_agent.py`

- `LLM_MODEL=deepseek-v4.1-flash make check-provider` 返回 `ok=true`，实际模型 `deepseek-v4-1-flash-260910`，138 token，2409.9ms。账户级免费额度墙已被付费路由绕开。
- 只跑 `cross-tool-chain` 一个 case：H1 与 H2 均 FAILED，分数 0.0，原因都是 `read_record` 缺必填 `id`；同一天更早的 H2 曾得到 0.3333，说明单次结果不稳定。
- 两条计费 run token 为 365 / 454，按 AIHubMix 空闲时段 `$0.155/M` 输入、`$0.62/M` 输出计，成本 `$0.000143` / `$0.000194`，合计 `$0.000337`。
- `cost_usd` 之前为 `null`：`live_agent` 没把单价传给 provider。已补 `--input-usd-per-million` / `--output-usd-per-million`，结果内记录 `pricing`（含来源）。
- 结论：付费通道和成本记录成立；单个弱模型 case 不能证明模型或 Harness 优劣，全量矩阵需另定模型与预算。证据见 `docs/evidence/paid-probe.md`。
- 回归：新增成本记录用例；全套 `528 passed, 1 skipped in 35.85s`。

## Case 清晰化 · 从猜参数到显式 schema

日期：2026-12-03｜范围：`benchmark/cases/core.py`、`src/aegisloop/harness/context.py`

- 问题：`cross-tool-chain` 只写“完成三个工具的有序流程”，没有记录 ID；同时 system prompt 只列工具名，模型看不到 `input_schema`，`read_record` 连续因缺 `id` 失败。
- 改动：8 个 case 目标补成具体输入；system prompt 增加每个工具的紧凑 JSON Schema；数据集版本升到 `core-v2`，重建 96 条计划，`plan_digest=734f4a4ad56eb812906d761785d13770c961c87bf7c597c5f6a3dbd00584fd0d`。
- 真实复跑：`deepseek-v4.1-flash` 的 `cross-tool-chain` H1/H2 均从 `0.0` 变为 `1.0`，都完成 `read_record → transform_record → write_record`；成本约 `$0.0004/次`。
- 回归：新增 schema 可见性、case 具体输入、core-v2 计划断言；全套 `534 passed, 1 skipped in 34.34s`。证据见 `docs/evidence/case-clarity.md`。
- 边界：只复跑 1 个 case；评分器未改，其他 case 的里程碑严格性未审计。

## Benchmark 评分器审计 · 从工具名到真实效果

日期：2026-12-03｜提交：`4db15c9`｜范围：`benchmark/runners/live_agent.py`、`live.py`、`execute.py`

- 原评分器只查工具名和 JSON 能否解析；`cross-tool-chain` 写回错误值、`approval-resume` 未校验审批决策、`large-tool-result` 接受任意 `mem://` 都能高分。
- 现在逐 case 校验参数、返回值、artifact URI 往返、skill 版本、审批决策与唯一写入、memory supersede、JSON 精确字段；部分完成按比例计分。
- 旁路同步：`live.py` 的 `structured-report` 校验精确字段，artifact 改为 `unscored`；`execute.py` 的确定性校准也校验同样字段。
- 真实模型 `deepseek-v4.1-flash` 跑完 8 case × 2 Harness：H2 全 1.0；H1 均值 0.4479（`large/skill/preference/conflict/approval` 明显掉分）。H1 `14,548 token / $0.004210`，H2 `9,900 token / $0.002917`。
- 审计中发现 `read_artifact` 描述会让模型把 `doc-a1` 当 artifact；已澄清为“只接受 artifact URI”，`research-multistep` 两套 Harness 复跑均 1.0。
- 回归：新增精确字段、错误写回、artifact 往返、审批决策/唯一执行等用例；全套 `543 passed, 1 skipped in 33.70s`。证据见 `docs/evidence/scoring-audit.md`。

## 真实矩阵首轮 · 32 组，H2 触顶

日期：2026-12-04｜运行提交：`4db15c9`｜入口：`benchmark/runners/live_agent.py`

- 2 模型（`deepseek-v4.1-flash`、`claude-sonnet-5`）× 2 Harness × 8 case × 1 次 = 32 run；全部 COMPLETED，无 quota。
- H2 两模型均 1.0；H1 为 0.4479（DeepSeek）和 0.4062（Claude），模型差 0.0417，单次样本不足以排名。
- 成本：DeepSeek H1/H2 `$0.004210 / $0.002917`，Claude H1/H2 `$0.112150 / $0.045720`；总计 `$0.164997 / 83,787 token`。
- 发现：H2 已触顶，直接补到 96 组只会重复满分；先加长工具链、恢复、压缩、审批中断等区分项。证据见 `docs/evidence/matrix-live-32.md`。
- 计划同步：矩阵模型改为实际 ID `deepseek-v4.1-flash`，参数元数据清空，重建 96 条计划，`plan_digest=e82cec5cccfaae73fb5a0ae03a3037ffa9d5076ecb77f65712812f9d8a87852e`。
- 回归：首次全量出现 8 失败，其中 4 个是 `test_benchmark_runner.py` 仍按旧模型名过滤，已同步为 `deepseek-v4.1-flash`；另 4 个持久化/端到端失败在单文件复跑与二次全量中均未复现，判定为本地 `.dev/pgdata` 残留状态，不是代码回归。确认后全套 `543 passed, 1 skipped in 34.40s`。

## 交付基线 · 544 项测试、五镜头与证据链

日期：2026-12-04｜运行提交：`4599bdd`（工作区 5 个未提交改动）｜范围：`docs/evidence-publishing.md`、`docs/frontend-main-flow.md`、`docs/demo-video.md`

- 测试环境改为一次性库 `aegisloop_verify`（迁移 head `0018`），全量 `544` 项：`543 passed, 1 skipped, 0 failed`，`34.58s`；`ruff check` 全绿。证据 `docs/evidence/raw/pytest-544.xml`。
- 共享库 `.dev/pgdata/aegisloop` 上复现 8 个假失败（4 个 benchmark 报告 + 4 个租约/并发）；一次性库上同文件复跑 `26 passed, 1 skipped`，全量 0 失败。根因是夹具只 `TRUNCATE` 三张表，其余表跨轮残留，不是代码回归。记录见 `docs/evidence/test-baseline.md`。
- 口径坑：集成测试只认 `AEGISLOOP_TEST_DATABASE_URL`；只设 `AEGISLOOP_DATABASE_URL` 会得到 `428 passed, 116 skipped`，那 116 个是 PostgreSQL 用例被跳过，不是通过。
- 确定性校准 `96/96`、`mean_score=1.0`（FakeModel，只证明聚合管线）；五镜头 demo `5/5`、9s；外部 `SIGKILL` 在 4 事件时中断、恢复后 8 事件、`seqs_gap_free=true`、`state_hash_matches_reference=true`，9s。
- 新增对外数据契约 `docs/evidence/site-summary.json`（含 commit、环境、三项测评、demo、压测与 6 条 `claims`，每条带原始文件与复跑命令）；原始件归档到 `docs/evidence/raw/`，`benchmark/results/*` 被 gitignore，公开前需从 `reports/` 复制。
- 前端勘察结论：`web/console.html` 已接真实 `POST /v1/tasks` 与事件读取，但审批页只读、无 `GET /v1/tasks` 与 `GET /v1/approvals` 列表接口、未接 SSE，主流程断在审批；设计见 `docs/frontend-main-flow.md`。
- 未做：真实矩阵未按当前提交复跑（沿用 `4db15c9` 的 32 组）；30 分钟 soak 未跑；前端未实现。


## core-v3 复合压力 case · H2 仍触顶，H1 被能力缺口压住

日期：2026-12-04｜入口：`benchmark/runners/live_agent.py`

- 新增 `long-horizon-composite`，一条任务串起检索、artifact URI 往返、skill 2.1.0、记忆偏好、报告落盘和最终引用；`DATASET_VERSION=core-v3`，108 条确定性计划，`plan_digest=5283adb29974522cddfbe1060202e52d1ab45d7f71837acb09664952b695a3ae`。
- 评分修正：报告标题在结论前不再判失败；最终答案必须同时有 artifact URI 和已选 skill，不再接受纯文字复述。
- 真实结果（n=3）：H1 DeepSeek `0.1667`、H1 Claude `0.1667`（1 个有效评分，2 次 403 余额不足）；H2 两模型均 `1.0`。12 run 中 10 完成、2 quota/余额失败，合计 `128,190 token / $0.184772`。
- 结论：复合 case 把 H1→H2 差距从约 `0.55` 放大到 `0.83`，但没有打破 H2 满分，仍不能给模型排名。Claude H1 的 403 已确认是 AiHubMix 账户余额不足，代码已把 `insufficient_user_quota` / `balance is insufficient` 归为 quota。
- 回归：确定性 108 组全绿；全套 `545 passed, 1 skipped in 36.34s`。证据 `docs/evidence/composite-v3.md`。


## core-v4 模型能力 case · 已接、真实首轮被余额挡住

日期：2026-12-04｜入口：`benchmark/cases/core.py`、`benchmark/runners/live_agent.py`

- 新增 `constraint-scheduling`（无工具、双 worker 最短 makespan + 关键路径）和 `conflicting-evidence`（2026-11 的 15 分钟 vs 2025-06 的 30 分钟，必须选新日期并读 `doc-c3`）；`DATASET_VERSION=core-v4`，132 条计划，`plan_digest=29f5dcb2374e71f900abb95c20ab314696ce964c4575e279ae3de41c058157f8`。
- 修 `read_document`：以前无论传什么 id 都返回 `doc-a1`，现在按 id 查找、找不到报错；否则冲突证据 case 会假通过。
- 验证：脚本化 provider 跑通两个 case 的完整 `run_case`，均 1.0；确定性 132 组全绿；全套 `552 passed, 1 skipped in 35.39s`。
- 真实模型：AiHubMix 余额耗尽，DeepSeek 与 Claude 都 403 `insufficient_user_quota`，因此 `core-v4` 没有真实分数。不能据此说这两个 case 能区分模型。
- 下一步：充值后先跑 2 case × 2 model × 2 Harness × 3 次 = 24 run 的探针；先确认可完成，再决定是否扩到全矩阵。证据 `docs/evidence/model-cases.md`。

## 评测渠道接入：百炼为默认、魔搭只冒烟

日期：2026-12-04｜入口：`src/aegisloop/core/providers.py`、`scripts/check_provider.py`、`benchmark/runners/live*.py`

- 新增 provider 预设（bailian/modelscope/aihubmix/deepseek），显式 `LLM_BASE_URL`/`LLM_MODEL` 永远覆盖预设；运行时 `LLM_PROVIDER` 默认仍是 `fake`，评测入口默认 `bailian`。
- `check_provider.py` 与 `live.py`/`live_agent.py` 均接 `--provider`，key 按预设变量回落（`DASHSCOPE_API_KEY`/`MODELSCOPE_API_KEY`…），结果与报告写 `provider`、`base_url`。
- `matrix.py` 的 4 家族/96 组计划与 `plan_digest` 不动，保留 AiHubMix 历史口径；渠道切换只作用于单模型入口。
- 验证：新增 11 项单元测试；ruff 全绿；全套 `581 passed, 1 skipped`（一次性库 `aegisloop_verify`，52.50s）。
- 未验证：真实 key 未配置，百炼/魔搭的连通性只能等用户提供 `DASHSCOPE_API_KEY`/`MODELSCOPE_API_KEY` 后跑 `make check-bailian`。
- 调研与口径：`docs/benchmark-relay.md`（价格、免费额度、魔粒限制、成本量级、故障排查、证据红线）。

## 真连通：百炼与魔搭都跑通（本机真实 key）

日期：2026-12-04｜入口：`scripts/check_provider.py`、`benchmark/runners/live_agent.py`

- 百炼：控制台新建 key `aegisloop-benchmark`，`/models` 返回 193 个；`make check-bailian` 成功，`deepseek-v4.1-flash` 788–810ms、约 60 token。公开域名与业务空间专属域名均可用。
- 魔搭：手机号登录并已绑阿里云实名；新建只读令牌，`/models` 39 个；`make check-modelscope` 用 `Qwen/Qwen3.8-Flash-Next` 成功（726ms、69 token）。`deepseek-ai/DeepSeek-V4.1-Flash` 在列表但返回 400 `has no provider supported`，已在预设与文档注明。
- 关键发现：DashScope 默认开思考，同一句 pong 烧 6039 输出 token / 29.7s；关闭后 3 token / 0.8s。已把 `enable_thinking=false` 做成预设级 `extra_body`，经适配器随每次请求发送（百炼/魔搭启用，aihubmix/deepseek 不用）。
- 端到端：`live_agent --provider bailian --cases research-multistep` 结果 `COMPLETED` 0.6667、2 步、2541ms、10 事件；只作链路验证，不作证据（单格无重复）。
- 回归：新增 6 项单测（预设开关、请求体透传）；ruff 全绿；全套 `587 passed, 1 skipped in 52.55s`。
- 文档：`docs/benchmark-relay.md` 增「实测记录」与思考模式口径。
