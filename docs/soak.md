# 长稳与发布门禁

## 长稳任务

`scripts/soak.py` 反复创建任务、启动独立 Worker 进程、读回事件并断言序号连续。它不是用
sleep 拖时间：

- 每轮都是一次完整的检索 → 写报告 → 收尾，事件落真实 PostgreSQL。
- 每 30 轮注入一次崩溃：Worker 提交两个事件后 `os._exit(137)`，租约过期、reaper 回收、重启续跑。
- 每 40 轮注入一次租约竞争：两个 Worker 进程同时抢同一个任务，只有一个能完成，事件不重复。
- 每 15 轮注入一次重复投递：同一幂等键调用写工具两次，只能有一次尝试。
- 墙钟只用来决定跑多久，不用来控制单个任务。

```bash
make soak     # 30 分钟
# 或自定义
.venv/bin/python scripts/soak.py --minutes 30 --report .dev/soak-report.json
```

## 首轮暴露的问题

首轮 30 分钟、3050 个任务出现 10 次失败（0.33%）。Worker 的取任务逻辑从全局队列领取任意 attempt，不是自己的任务就 `complete` 掉再重试；并发与恢复场景下，这既会替别的任务收尾，也会让自己的租约被另一进程收走。表现有三种：stderr 为空的非零退出、事件少一个（`[1,2,3,4,5]`）、以及 `ReducerError: Expected event_seq 3, got 1`——用 A 任务的状态去套 B 任务的事件。

修复分两步：

1. 队列增加定向领取 `claim_task(task_id, ...)`，SQL 带 `task_id` 条件，Worker 只领自己任务的 attempt，不再 `complete` 别人的；`tests/integration/test_claim_targeting.py` 固定“只拿目标任务、别的不动、二次领取为空”这一行为。修复后 5 分钟 540 个任务 0 失败。
2. 第二轮 30 分钟仍有 2 次失败（0.06%），是 `available_at` 与领取时刻的微秒级错位：任务短暂“未到可领时间”。领取语句加 1 秒容差，Worker 领取失败以 0.5 秒间隔重试至多 4 次；容差只吸收重试退避的软延迟。

三轮数字与最终结果见证据文档。

## 全新环境复跑

在一台没有本仓库任何缓存与虚拟环境的机器上：

```bash
git clone https://github.com/shenge-work/aegisloop-runtime.git
cd aegisloop-runtime
make setup                 # uv venv + 安装 .[dev,local-db]
make db-up                 # 终端 1，启动嵌入式 PostgreSQL 16.2 + pgvector 0.6.2
make migrate               # 终端 2
AEGISLOOP_TEST_DATABASE_URL="$(make db-url)" make test
AEGISLOOP_DATABASE_URL="$(make db-url)" make demo
make scan
```

记录：`make demo` 依赖数据库已启动并迁移，README 已写明；没有其他缺失步骤。

## 公开内容扫描

`scripts/scan_public.py --history` 扫描当前树与全部 Git 历史，规则覆盖：

- 模型与云厂商密钥前缀、私钥头、带密码的连接串；
- 绝对家目录路径、企业邮箱与公司/集团后缀；
- 内部域名与第三方私有代码来源标识。

本地开发占位（`aegisloop:aegisloop@`）与系统共享目录在规则里显式豁免并注明原因。

## 结果

见 `docs/evidence/D10-001.md`。
