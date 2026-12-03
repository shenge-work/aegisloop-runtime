# 环境基线与启动

本文记录本机实际可用的开发环境、启动顺序和自检方式。执行计划见 [execution-playbook.md](execution-playbook.md)，实际验证结果见 [verification-log.md](verification-log.md)。

## 实测基线（2026-12-03）

| 项 | 版本 / 状态 | 说明 |
|---|---|---|
| 操作系统 | macOS 26.2，arm64 | 开发机 |
| Python | 3.12.14（`.venv`） | 项目要求 3.12–3.14 |
| 包管理 | uv（已安装） | 用 `uv venv`、`uv pip install` |
| PostgreSQL | 16.2，嵌入式 | 由 `pgserver` 提供，数据目录 `.dev/pgdata` |
| pgvector | 0.6.2 | 已随嵌入式 PostgreSQL 启用 |
| Docker | CLI 存在，守护进程不可用 | 不依赖 Docker 也能开发 |
| Homebrew / Lima | 未安装 | 因此不走 Colima 路线 |
| 模型接入口径 | OpenAI 兼容中转（`LLM_API_KEY` 在本地 `.env`，不入库） | 免费额度有限，额度耗尽时基准会记录 quota 并按设计部分重跑 |

## 两条启动路线

### 路线 A：嵌入式 PostgreSQL（本机默认）

无需 Docker 或 Homebrew，使用 `pgserver` 提供的真实 PostgreSQL 二进制：

```bash
uv venv .venv --python 3.12
uv pip install --python .venv/bin/python -e ".[dev,local-db]"

make db-up      # 启动并常驻，打印连接串
make migrate    # 执行 Alembic 初始迁移
scripts/check-env.sh
```

`make db-up` 使用 `cleanup_mode=None`，脚本退出后数据库继续运行；数据目录 `.dev/pgdata` 已被 `.gitignore` 排除。

导出连接串供其他进程使用：

```bash
export DATABASE_URL="$(make db-url)"
```

### 路线 B：Docker Compose（守护进程可用时）

```bash
cp .env.example .env
docker compose up --build
.venv/bin/alembic upgrade head
```

当前机器 Docker 守护进程不可用，此路线未实测，不能据此宣称容器环境已验证。

## 自检

```bash
scripts/check-env.sh
```

自检区分两类输出：

- `[blocked]`：缺少解释器或核心依赖，退出码为 1，必须先修复。
- `[optional]`：Docker、模型密钥、嵌入式数据库缺失，不阻断本地开发与测试。

## 已知约束

- `pgserver` 只提供 CPython 3.9–3.12 的 wheel，因此放在独立 `local-db` extra，`dev` extra 不引入它，避免影响 CI 与其他 Python 版本。
- 嵌入式数据库是本地开发便利方案，不是生产部署方式；生产仍使用独立 PostgreSQL 16 + pgvector。
- API 默认仍使用内存适配器，启动数据库不等于持久化执行已完成；持久化适配器属于 D1 范围。
- 真实模型评测走 OpenAI 兼容中转（`LLM_BASE_URL` + `LLM_MODEL` + `LLM_API_KEY`，默认 AiHubMix），没有 `DEEPSEEK_API_KEY` / `ANTHROPIC_API_KEY` 这条路径了；缺键时只跑确定性桩，`make check-provider` 可在花钱前先验通。

## 关键配置项（2026-12-03 增补）

| 变量 | 默认 | 作用 |
|---|---|---|
| `PERSISTENCE_BACKEND` | `memory` | `postgres` 才启用事务、租约与常驻 worker |
| `REGISTERED_HARNESS_VERSIONS` | `h1-basic-v1` | 允许执行的 harness 版本清单，空值启动即失败 |
| `EVENT_PAYLOAD_MAX_BYTES` | `262144` | 事件 payload 上限；超限截断并留标记，最小 1024 |
| `FILE_TOOL_WORKSPACE_LAYOUT` | `true` | 文件工具四区（uploads/deliver/tmp/repos）约束开关 |
| `AUTHZ_MODE` | `enforce` | RBAC 判定模式：`shadow` 只审计不放行拦截，生产不允许 shadow |
| `AUTHZ_TENANT_ROLE_MAP` | 空 | 租户/主体 → 角色的配置基线，可被 `authz_grants` 表覆盖 |
| `PLAN_APPROVAL_TTL_SECONDS` | `900` | 计划审批超时，过期的计划由 sweeper 处理 |
| `APPROVAL_TTL_SECONDS` | `900` | 工具审批 TTL；过半升级、到期关任务 |
| `NOTIFICATION_WEBHOOK_URL` | 空 | 审批通知 webhook；空表示未配置，outbox 保留消息并记失败回执 |
| `NOTIFICATION_TIMEOUT_SECONDS` | `10` | webhook 请求超时 |
| `WORKER_MAX_INFLIGHT` | `0` | 全局非终态任务上限；0 关闭准入闸，正数超限返回 429 |
| `WORKER_MAX_STEPS` | `40` | 单次 attempt 的模型步数硬上限；为 30 分钟任务留出步数，实际墙钟取决于单步耗时 |
| `STEP_TIMEOUT_SECONDS` | `300` | 单次模型/工具调用的外层截止时间；模型超时记 `STEP_TIMEOUT`，工具超时记 `RECONCILE_REQUIRED`，真实 provider 下必须大于 `LLM_TIMEOUT_SECONDS` |
| `ADMISSION_RETRY_AFTER_SECONDS` | `5` | 429 的 `Retry-After` 秒数，至少 1 |
| `BENCHMARK_REPORT_DIR` | `benchmark/reports` | `GET /v1/benchmark-runs` 读取的报告目录，相对进程 cwd |
| `SKILL_ALWAYS_ON_TOKEN_BUDGET` | `400` | `always_on` 技能正文的估算 token 上限；0 关闭常驻通道 |
| `PROMPT_RENDER_MODE` | `artifact` | `PROMPT_RENDERED` 正文口径：artifact / inline / hash |

## 常见故障

| 现象 | 原因 | 处理 |
|---|---|---|
| `configparser.MissingSectionHeaderError` | `alembic.ini` 缺少 `[alembic]` 段头 | 已修复；若再次出现，检查文件首行 |
| `FileNotFoundError` 连接 socket | 使用了相对路径的 `host=` | 必须传绝对路径 |
| `UnicodeError: label empty or too long` | DSN 的 `host=` 被当作域名解析 | 确认 `host` 是 socket 目录绝对路径 |
| 数据库重启后数据消失 | 数据目录落在临时目录 | 使用仓库内 `.dev/pgdata` |
