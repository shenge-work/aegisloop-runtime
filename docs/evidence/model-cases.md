# 模型能力 case（core-v4）

日期：2026-12-04｜状态：case 与评分已接、脚本化验证通过、真实模型待充值

## 为什么加

`core-v3` 的复合 case 仍然被 H2 满分，证明它测的是 Harness 能力，不是模型能力。要区分模型，需要加“Harness 无法代劳、只能由模型做对”的 case。

`core-v4` 新增两个：

- `constraint-scheduling`：两个 worker、四个任务、两条先后约束，要求最短 makespan 和关键路径。没有工具，模型必须自己排程。正确答案是 `{"makespan": 7, "critical_path": ["A", "C"]}`。
- `conflicting-evidence`：语料里同时有 2026-11 的“15 分钟”和 2025-06 的“30 分钟”，模型必须选新日期、读 `doc-c3`、在报告和最终答案里引用 `doc-c3` 与 `15`。

评分只认提交事件：调度 case 校验 JSON 精确键和值；冲突证据 case 校验检索到两份日期文档、真的读了 `doc-c3`、报告 artifact 含 `doc-c3`/`15`、最终答案含两者。只复述旧结论或只写工具名都拿不到分。

## 验证

- 脚本化 provider 跑通两个 case 的完整 `run_case`：调度 case 无工具直接 1.0；冲突证据 case 依次 `search_documents → read_document(doc-c3) → write_report → final` 得 1.0。
- `read_document` 改为按 `id` 真查文档，找不到就报错；此前无论传什么 id 都返回 `doc-a1`，会让冲突 case 变成假通过。
- 确定性矩阵 `132/132` 完成，`mean_score=1.0`；全套 `552 passed, 1 skipped in 35.39s`。
- `DATASET_VERSION=core-v4`，计划 132 条，`plan_digest=29f5dcb2374e71f900abb95c20ab314696ce964c4575e279ae3de41c058157f8`。

## 真实模型状态

AiHubMix 账户余额已耗尽：DeepSeek 和 Claude 都返回 403 `insufficient_user_quota`。因此 `core-v4` 两个 case 没有真实模型分数，不能拿来给模型排名，也不能说它们“能区分模型”。

充值后最小复跑是 2 case × 2 model × 2 Harness × 3 次 = 24 run；先跑 1 次探针确认两个 case 都能完成，再补重复。

## 边界

- 调度 case 是单点答案，答对不等于通用规划能力；它只证明多约束推理。
- 冲突证据 case 的日期和文档是固定的，不能证明开放域事实核查。
- 真实模型未跑，当前所有 1.0 都来自脚本化/确定性路径，不能当模型质量。
