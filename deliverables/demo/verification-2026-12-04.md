# 复验记录 · 2026-12-04

本文件记录交付前的最后一次实跑，用于对齐 PDF 中的数字。所有命令都在本机执行，输出 JSON 原样保存在本目录。

---

## 0. 环境与基线

| 项 | 值 |
| --- | --- |
| 机器 | macOS，Apple Silicon |
| Python | 3.12（仓库内 `.venv`） |
| 数据库 | PostgreSQL 16 + pgvector，嵌入式实例（`scripts/dev_db.py`），无 Docker |
| 代码基线 | `0f75425`（全码 `0f7542573bac3d47e1ed5bf122db3dc2ba9ca79e`，含全部代码、证据与视频管线，已推送） |
| 远端 HEAD | `14f2beb`（本地 HEAD 与 `origin/main` 一致，`origin/main..HEAD` 为空，已推送；`0f75425` 之后均为纯文档 / demo manifest 与装配登记小提交，评测代码基线仍为 `0f75425`） |
| 测试库 | 一次性库 `aegisloop_deliver`，跑前重建并 `alembic upgrade head` |

> PDF 封面与本记录引用的代码基线为 `0f75425`；测试与静态检查确定跑在该提交树上。两个 demo JSON 于同日在本机产生，属功能链路实跑输出。

---

## 1. 静态检查

```bash
.venv/bin/ruff check src benchmark demo tests scripts
.venv/bin/ruff format --check src benchmark demo tests scripts
```

结果：`All checks passed!`、`261 files already formatted`。

---

## 2. 自动化测试

```bash
AEGISLOOP_TEST_DATABASE_URL=<aegisloop_deliver> .venv/bin/python -m pytest -q \
  --junitxml=/tmp/pytest-deliver.xml
```

| 指标 | 值 |
| --- | --- |
| 用例总数 | **592** |
| 通过 | **591** |
| 失败 | **0** |
| 错误 | **0** |
| 跳过 | **1** |
| 耗时 | **50.458s** |

跳过项是内存队列不支持行锁的预期用例（`test_one_hundred_concurrent_claims_yield_one_lease[memory]`），不是环境问题；PostgreSQL 路径由契约测试覆盖。JUnit 原件在仓库 `docs/evidence/raw/pytest-core-v5.xml`。

---

## 3. 五镜头演示（`make demo`）

退出码 `0`，输出见 `demo-2026-12-04.json`。

| 镜头 | 断言字段 | 实测 |
| --- | --- | --- |
| normal | `worker_exit` / `model_calls` / `tool_calls` / `artifact_matches` | `0` / `3` / `2` / `true`；事件序号 1–8 |
| recovery | `crashed_after_events` / `reaped_attempts` / `final_events` / `seqs_gap_free` / `state_hash_matches_reference` | `4` / `1` / `8` / `true` / `true` |
| cross-tenant | `owner_read` / `intruder_denied` / `unknown_uri_denied` | `true` / `2` / `true` |
| duplicate-effect | `responses_equal` / `attempt_count` | `true` / `1` |
| approval-gate | `worker_exit` / `report_tool_calls` / `artifact_created` | `3` / `1` / `false` |

读法：正常任务 8 条事件；进程在第 4 条事件后被杀，reaper 捞起 1 次尝试，事件续写到第 8 条，序号无空洞，最终状态哈希与参考一致。跨租户读取被拒 2 次；同一幂等键重复投递只产生 1 次尝试、两次响应字节相同；审批未批准时 worker 以 `3` 退出，产物不存在。

---

## 4. 外部 SIGKILL（`make kill-demo`）

退出码 `0`，输出见 `kill-demo-2026-12-04.json`。

```json
{
  "external_signal": "SIGKILL",
  "killed_returncode": -9,
  "events_at_kill": 4,
  "reaped_attempts": 1,
  "final_events": 8,
  "seqs_gap_free": true,
  "state_hash_matches_reference": true,
  "normalized_hash": "70860dff7483cf39676565c7eaf39d242442dc8ffcd2fe08118faab0baefb9c2"
}
```

这次 kill 来自**另一个进程**（`kill -9`），不是被测代码自己调用 `os._exit`。它证明的是：进程被操作系统直接终止后，租约过期 → reaper 接管 → 从事件流续跑 → 状态可复算。

> `demo` 与 `kill-demo` 是两次独立运行，各自有独立的任务与参考哈希，两个 `normalized_hash` 不相等是正常的；每个文件内部自洽即可。不要跨文件对比哈希。

---

## 5. 本次**没有**重跑的部分

| 项 | 原因 | 现有依据 |
| --- | --- | --- |
| 30 分钟长稳 `make soak` | 本次交付复验只覆盖功能链路，长稳耗时 30 分钟 | `docs/evidence/D10-001.md`（2026-12-03：3050/3050、101 恢复、0 失败） |
| 单任务 31 分钟 `make soak-single` | 同上 | `docs/evidence/P0-4-single-30min.json`（1880.9s、25 步、28 事件） |
| core-v5 390 组 live benchmark | 需真实模型额度，报告已固定版本 | `docs/evidence/raw/matrix-live-core-v5.json`、`stats-live-core-v5-all.json`（基线 `0f75425`；首轮 312 + 补跑 78，总体均值 0.7863） |
| 96 组 FakeModel 校准 | 确定性，可随时复跑 | `make benchmark`，报告在 `benchmark/reports/` |

> 面试时如被追问，明确说「长稳和 live 评测是对应基线日期的记录，今天复验的是功能链路与测试套件」，不要含糊成「今天全跑过」。

---

## 5.1 演示视频（`video/manifest.json`）

| 文件 | 时长 | 音轨 / 版式 | 说明 |
| --- | --- | --- | --- |
| `video/feature-full.mp4` | 212.80s | h264 + AAC 44.1kHz 单声道；`fit-pad` 1920×1080 | 带旁白正片；旁白为**免费 AI 语音**（Edge TTS，`zh-CN-YunyangNeural`，非真人录音），字幕已烧录，附 srt/ass |
| `video/feature-full-silent.mp4` | 212.80s | 无音轨；`fit-pad` 1920×1080 | 无声母版，供后期配音或替换音轨 |
| `video/vertical-full.mp4` | 61.20s | h264 + AAC 44.1kHz 单声道；`reflowed` 1080×1920 | 竖版为重排（fit-width 缩排、上下留背景），**不是中心裁切**；长行主动换行；含同款 AI 旁白与烧录字幕，附 srt/ass |

> 正片时长包含同 run 回放的静态停留；本次真实执行约 33s，实拍片段约 27s，回放段是同一 run transcript 的静态卡片停留，不是实时执行时长。视频时长、版式与音轨字段均取自 `video/manifest.json`；回放段事件归属断言：5 个自有任务前缀，启动时倾倒的 12 个历史残留前缀已剔除、不进入回放段；实拍屏幕区域已强模糊脱敏，含个人信息的原始片段未进交付包。未生成的视频字段保持空列表，不填占位值。

---

## 6. 复跑命令

```bash
make db-up            # 终端 A，保持运行
make demo             # 终端 B，约 60s
make kill-demo        # 约 40s
make test             # 需要 AEGISLOOP_TEST_DATABASE_URL
make recompute-stats  # 从原始 JSON 复算均值 / 95% CI / token 表
make cost-gate        # 探针 + 成本闸门，配额阻塞即停
make demo-video-dryrun / make demo-video   # 录屏 dry-run；正式录制装配正片与竖版
```
