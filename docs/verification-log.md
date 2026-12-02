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
