# 测试与测评的对外证据链

日期：2026-12-04｜状态：方法已定，本次基线数据已落盘｜关联：`docs/verification-log.md`、`docs/evidence/raw/`

这份文档解决一个问题：**怎么让别人相信这些测试和测评真的跑过，而不是一张截图。**

答案不是"多写几句结论"，而是让每个数字都能顺着一条链走回原始文件、命令和提交。下面这套东西同时也是个人站展示页的数据契约。

## 一、可信由三件事组成

1. **可复跑**：给出命令、环境、数据库准备方式，任何人照着做能得到同一形状的结果。
2. **原始数据**：保留 `pytest` 的 JUnit XML、benchmark 报告 JSON、demo 输出 JSON，而不是只留一句"全部通过"。
3. **口径诚实**：假模型/真模型、样本量、跳过项、失败项、代码提交、工作区是否干净，全部写在数据旁边。

缺任何一条，数据就只能当宣传材料，不能当证据。

## 二、四层证据，各管一件事

| 层 | 内容 | 存放位置 | 用途 |
| --- | --- | --- | --- |
| L0 命令层 | `make` 目标、一次性数据库配方、环境变量 | 本文第四节、`docs/environment.md` | 让人能重做 |
| L1 原始层 | JUnit XML、benchmark 报告、demo 输出 | `docs/evidence/raw/` | 让数字有出处 |
| L2 汇总层 | `docs/evidence/site-summary.json` | 仓库内，可直接被站点读取 | 让页面不用手抄数字 |
| L3 叙事层 | 演示视频、图文 | 个人站 / 视频平台 | 让人看懂，但**不作为数据源** |

L3 永远不能反过来当证据。视频里说"70 任务/秒"，页面上必须能点回 L1 的 JSON。

## 三、本次实跑基线（2026-12-04）

运行提交 `4599bdd`（工作区有 5 个未提交改动，属另一会话在改矩阵与文档；发布前需在干净提交上重跑一次）。

| 项 | 结果 | 口径 | 原始证据 |
| --- | --- | --- | --- |
| 全量测试 | 543 passed / 1 skipped / 0 failed，共 544 项，34.6s | 一次性库 `aegisloop_verify`，迁移到 `0018` | `docs/evidence/raw/pytest-544.xml` |
| 静态检查 | `ruff check` 全绿 | 同上提交 | 本文记录，命令见下 |
| 确定性测评（校准） | 96/96 完成，均值 1.0，成功率 1.0 | **FakeModel，只证明聚合管线，不证明模型质量** | `docs/evidence/raw/bench-calibration-96.json` |
| 真实模型矩阵 | 32 组，全部完成，均值 0.7135，`$0.164997` / 83,787 token | 2 模型 × 2 Harness × 8 case × 1 次，`core-v2` | `docs/evidence/raw/matrix-live-32.json`、`docs/evidence/matrix-live-32.md` |
| 五镜头 demo | 5/5 通过，9s | 正常 / 恢复 / 跨租户 / 幂等 / 审批 | `docs/evidence/raw/demo-five-shots.json` |
| 外部 SIGKILL | 3 步后杀进程，4 事件时中断，恢复后 8 事件、序号无空洞、状态哈希一致 | 真实进程 + 真实租约 | `docs/evidence/raw/demo-external-kill.json` |
| 双 worker 压测 | 40 任务、70.654 任务/秒、p50 182.8ms、p95 279.6ms | 2 worker × 2 并发，run `e5ef4212`（2026-12-03） | `docs/load-two-workers.json` |

唯一跳过项是 `test_one_hundred_concurrent_claims_yield_one_lease[memory]`：内存队列没有行锁，跳过属预期，不是遗漏。

真实矩阵的分档必须一起展示，否则会被读成"项目只有 0.71 分"：

| 配置 | 均值 | token | 成本 |
| --- | ---: | ---: | ---: |
| `deepseek-v4.1-flash` × `h1-basic-v1` | 0.4479 | 14,548 | $0.004210 |
| `deepseek-v4.1-flash` × `h2-enhanced-v1` | 1.0000 | 9,900 | $0.002917 |
| `claude-sonnet-5` × `h1-basic-v1` | 0.4062 | 45,875 | $0.112150 |
| `claude-sonnet-5` × `h2-enhanced-v1` | 1.0000 | 13,464 | $0.045720 |

读法写在数据旁边：H2 已触顶（8 个 case 没有区分度），H1 两模型只差 0.0417 且每格 1 次，不能拿来排名。这正是"证据"和"宣传"的分界线。

## 四、复跑配方（必须用一次性数据库）

```bash
# 0. 依赖
.venv/bin/python -m pip list >/dev/null   # 已执行 make setup

# 1. 一次性库：不要复用 .dev/pgdata 里的 aegisloop
.venv/bin/python scripts/dev_db.py --sql "DROP DATABASE IF EXISTS aegisloop_verify"
.venv/bin/python scripts/dev_db.py --sql "CREATE DATABASE aegisloop_verify"
SOCK=$(.venv/bin/python scripts/dev_db.py --url-only | sed 's/.*host=//')
URL="postgresql+asyncpg://postgres@/aegisloop_verify?host=$SOCK"

# 2. 迁移到当前 head
AEGISLOOP_DATABASE_URL="$URL" .venv/bin/alembic upgrade head

# 3. 全量测试 + 机器可读结果
AEGISLOOP_TEST_DATABASE_URL="$URL" AEGISLOOP_DATABASE_URL="$URL" \
  .venv/bin/python -m pytest -q --junitxml=docs/evidence/raw/pytest-544.xml

# 4. 确定性校准（不调用真实模型，不花钱）
PYTHONPATH=src:. .venv/bin/python -m benchmark.runners.execute --repeat 3

# 5. 五镜头与外部 kill
PYTHONPATH=src:. AEGISLOOP_DATABASE_URL="$URL" .venv/bin/python -m demo.run_demo \
  > docs/evidence/raw/demo-five-shots.json
PYTHONPATH=src:. AEGISLOOP_DATABASE_URL="$URL" .venv/bin/python -m demo.external_kill \
  > docs/evidence/raw/demo-external-kill.json
```

真实模型矩阵要 `LLM_API_KEY`，入口是 `make benchmark-agent`（`benchmark/runners/live_agent.py`）。跑之前先看 `docs/evidence/matrix-live-32.md` 的结论：当前 case 集已触顶，重复跑只会烧钱。

## 五、必须写进方法的坑：共享库残留会造成"假失败"

第一次全量跑在共享的 `.dev/pgdata` 上，出现 8 个失败：

- `test_benchmark_runner.py` 4 个（当时矩阵代码正在被另一会话修改，属真实的在途不一致）；
- `test_attempt_queue.py` 4 个（跨租户、重复领取、100 并发只应 1 个赢家）。

在一次性库上单文件复跑，26 项全过；全量复跑 544 项全过。`docs/verification-log.md` 里 2026-12-04 那条也记录过同一现象。

根因不是代码，是测试夹具只 `TRUNCATE tasks, task_events, task_attempts`，其余表（审批、租约历史、审计）会跨轮残留，`task-1` 这类固定 ID 的用例就会撞车。

所以：

- 对外证据一律在一次性库上采集，命令里把库名写死；
- 测试入口未来应改成"每个 session 一个临时 schema"，这条列进落地清单 P1；
- 页面上的失败数必须能解释到具体用例名，不能只写"偶发"。

## 六、站点怎么展示

数据文件：`docs/evidence/site-summary.json`（已按下面 schema 生成）。页面只读这一个文件，不手写数字。

核心字段：

| 字段 | 含义 |
| --- | --- |
| `commit` / `worktree_dirty` / `generated_at` | 数据对应哪次提交、工作区是否干净、何时生成 |
| `environment` | Python、PostgreSQL、迁移 head、操作系统 |
| `tests` | 总数、通过、失败、跳过、耗时、命令、JUnit 路径与 sha256 |
| `lint` | 静态检查结论 |
| `benchmarks[]` | 每项带 `mode: calibration\|live`、样本量、均值、成本、原始文件与 sha256 |
| `demo[]` | 每个镜头的结论字段（事件数、序号连续性、哈希一致、拒绝次数等） |
| `load` | 吞吐、p50/p95、任务数、run id |
| `claims[]` | **页面真正渲染的"可验证主张"**，每条含 `claim`、`evidence`（文件路径）、`reproduce`（命令） |

页面结构（个人站 `/runtime` 一屏到底，不做花活）：

1. **一句话主张 + 四个数字**：544 项测试全过、5 个故障镜头、70 任务/秒、H2 1.0。
2. **测试卡**：通过/跳过/失败 + 命令 + "查看原始 XML"。
3. **测评卡**：校准 96 与真实 32 分成两栏，各自带 `fake` / `live` 标签和成本。
4. **故障演示卡**：五个镜头一行一个，点开是当次 JSON 的关键字段。
5. **复跑区**：贴第四节的四条命令 + 数据库准备，末尾放 `sha256` 对照表。

每张卡片的固定格式是四行：结论、口径、证据、复跑。少一行就不上线。

## 七、六条诚实性红线

1. 校准跑必须标 `FakeModel`，不能和真实模型结果放同一张表里比。
2. 每个百分比旁边必须有样本量；1 次重复不叫趋势。
3. 失败和跳过必须列出来，包括原因。
4. 数据必须绑定 commit；工作区不干净时，页面标"预发布"。
5. 视频、截图、口播都不能当数据源，只能指向数据。
6. 没有原始文件的数字不上站；宁可不写。

## 八、公开边界

- `benchmark/results/*` 被 `.gitignore` 排除，公开需要的报告已复制到 `docs/evidence/raw/`（`matrix-live-32.json` 等）。
- 对外文件不含 API Key、租户真实名、内部地址；发布前跑 `make scan`（`scripts/scan_public.py --history`）。
- 原始 JSON 里的 `local://` 产物 URI 是本机内容哈希，不含路径，可以直接公开。

## 九、落地清单

**P0（让这套东西一条命令产出）**

- 新增 `make evidence`：一次性库 → 迁移 → pytest（JUnit）→ 校准测评 → 两个 demo → 汇总 JSON。
- 新增 `scripts/build_site_summary.py`：读 JUnit + 报告 + demo JSON，生成 `docs/evidence/site-summary.json`，自动写 sha256 与 `worktree_dirty`。
- 页面上线前把 `site-summary.json` 与 `docs/evidence/raw/` 一起发布。

**P1（让数据更硬）**

- 测试夹具改临时 schema，消灭共享库残留这一类假失败。
- 真实矩阵补第二、三次重复，给出方差后再谈模型差异。
- 加一个 `claims` 与 `evidence` 的链接校验脚本：页面里每个数字必须能解析到存在的文件。

**P2（加分项）**

- 证据包 zip：单任务导出 `task + events + trace + audit verify + 产物`，给第三方复核用。
- CI 每周在干净容器跑一次，把结果推到页面，形成时间序列。

**不做**

- 不做"实时大屏"式的假动效；不做自动生成结论的文案机器人；不把视频当证据。
