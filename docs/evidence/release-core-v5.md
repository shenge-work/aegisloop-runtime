# core-v5 版本闭环记录

日期：2026-12-04｜仓库：https://github.com/shenge-work/aegisloop-runtime
基线起点：`4502b9d`（本地领先 origin/main，未推送）｜闭环终点：`0f75425`

## 一、结论

- **推送成功**：远端 `main` 已从 `87b7454` 推进到 `0f75425`，远端从此可复跑 core-v5。
- **扫描全绿**：终轮 `make scan`（含 `--history`）0 命中、退出码 0；未提交任何含密钥、个人绝对路径或未脱敏数据的内容。
- **快照已落盘**：`08-源码快照/` 内按最终提交生成只读 zip，仅含受版本控制文件，不含 `.env`、`.venv`、`.dev/`、`__pycache__`。
- **测试与 lint 全绿**：独立一次性库 `aegisloop_verify` 跑完全量 pytest；`ruff check` 与 `ruff format --check` 均通过。

## 二、本次提交列表

| 短码 | 全码 | 标题 | 改动文件数 |
| --- | --- | --- | --- |
| `409fdfe` | `409fdfea8f6ac13bd89c9a36ac23a48509af8b5d` | chore(security): 收窄公开树扫描白名单到精确 fixture 字面量 | 2 |
| `158a993` | `158a9939797bd09ac30aab86395535a3faf035ca` | benchmark: core-v5 grid, hard cases, glm family and live stats | 48 |
| `fd62c44` | `fd62c445121653b97744ecdcb0832e626ce038f6` | demo: real-time recorder, capture and narration/vertical layout | 17 |
| `d8a3a55` | `d8a3a55e4b3e9757627ca91cf3b8bab08baa457b` | build: add cost-gate, recompute-stats and demo-video targets | 1 |
| `0f75425` | `0f7542573bac3d47e1ed5bf122db3dc2ba9ca79e` | docs: sync README, verification log index and evidence index | 5 |

提交口径：逐个路径 stage，未使用 `git add -A`；提交信息为英文 type 前缀 + 中文正文，逐条说明「为什么」。

## 三、安全扫描记录

| 阶段 | 命令 | 扫描文件数 | 命中数 | 退出码 |
| --- | --- | --- | --- | --- |
| 提交前 | `make scan`（`scan_public.py --history`） | 370 | 0 | 0 |
| 提交后首轮 | 同上 | 422 | 1（真实泄漏，见下） | 1（按约束停止，未推送） |
| 终轮 | 同上 | 422 | 0 | 0 |

### 首轮命中与处置

- 命中文件：`docs/evidence/raw/pytest-core-v5.xml`，第 1 行，规则 `absolute_home_path`，样本为用户主目录下的绝对路径前缀。
- 成因：跳过用例的消息里带本机绝对路径前缀（`tests/recovery/test_attempt_queue.py:168`）。
- 处置：把 XML 中的绝对前缀替换为相对路径，**没有改动扫描规则**，也没有放宽白名单；因相关提交尚未推送，重写了本地提交后再终扫。
- 复核：终轮树扫描与历史回放均 0 命中；`git ls-files` 中无 `.env`、`.venv`、`.dev/`、`__pycache__` 条目。

## 四、推送结果

- 结果：**成功**。
- 远端 ref 变化：`87b7454..0f75425  main -> main`。
- 推送后远端 `refs/heads/main`：`0f7542573bac3d47e1ed5bf122db3dc2ba9ca79e`（与本地 HEAD 一致）。
- 推送时间：2026-12-04 10:54:24 CST（UTC+8）。
- `git log --oneline -6`：

```
0f75425 docs: sync README, verification log index and evidence index
d8a3a55 build: add cost-gate, recompute-stats and demo-video targets
fd62c44 demo: real-time recorder, capture and narration/vertical layout
158a993 benchmark: core-v5 grid, hard cases, glm family and live stats
409fdfe chore(security): 收窄公开树扫描白名单到精确 fixture 字面量
4502b9d benchmark: add model-owned core-v4 cases
```

## 五、源码快照

- 生成方式：`git archive --format=zip --output <zip> HEAD`，只打包该提交受版本控制的文件。
- 快照位置：交付包 `08-源码快照/aegisloop-runtime-0f75425.zip`
- 字节数：`1039506`
- SHA-256：`8eb0e267e1662a3a74a758e7a2384af1cc2a26b6e6a086b933ff14e8a16a465b`
- 包内复核：`unzip -l` 无 `.env`、`.venv/`、`.dev/`、`__pycache__` 条目。

## 六、提交后测试与 lint

| 项 | 结果 |
| --- | --- |
| 全量 pytest | `591 passed, 1 skipped, 1 warning in 51.20s`，0 failed / 0 errors |
| `ruff check src benchmark demo tests scripts` | All checks passed!（退出码 0） |
| `ruff format --check src benchmark demo tests scripts` | 283 files already formatted（退出码 0） |

测试库：独立一次性库 `aegisloop_verify`（嵌入式 pgserver，socket 数据目录 `.dev/pgdata`），未与开发库混用；迁移已先升到 head。

## 七、未入库 / 排除项说明

- `.env`：含真实密钥，保持 gitignore 之外，未提交、未打包。
- `docs/evidence/raw/demo-video/`：录屏素材目录，manifest 与 concat 记录本机绝对路径且含大体积 mp4，已在 `.gitignore` 排除，只留本机与交付包，不进公开仓库。
- `docs/evidence/raw/pytest-544.xml`：历史基线 JUnit，含本机绝对路径，仅留本机，未入库。
- 本次闭环未改动评分器、未删失败 case、未重跑 312/390 组评测、未重渲染 PDF。

## 八、复跑命令

```bash
# 扫描（树 + 历史）
make scan

# 全量测试（独立库；DSN 按本机 socket 替换库名）
AEGISLOOP_TEST_DATABASE_URL="postgresql+asyncpg://postgres@/aegisloop_verify?host=$PWD/.dev/pgdata" \
PYTHONPATH=src .venv/bin/python -m pytest -q

# Lint
.venv/bin/ruff check src benchmark demo tests scripts
.venv/bin/ruff format --check src benchmark demo tests scripts
```

## 七、后续小提交

- `5689478`：`docs: record the core-v5 release closure`（仅新增本文件，代码零差异）。
- 其后还有一次演示细节提交，只改 `demo/recorder/assemble.py`（把无声母版登记进 manifest 顶层 `silent_master_artifact`），不影响评测口径。
- 源码快照 `08-源码快照/aegisloop-runtime-0f75425.zip` 仍对评测基线 `0f75425` 生成；上述两次提交只涉及文档与演示装配，未进快照，core-v5 复跑不受影响。
