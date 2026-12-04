# core-v5 评测回填清单

日期：2026-12-04｜状态：**已回填完成**。本包全部评测材料已按仓库 core-v5 真实口径重算并重渲染 PDF；旧 core-v2 32 组降级为历史对照，不与 v5 同表混算。

## 回填口径（单一数字源 `_source/numbers.json`）

- 网格：5 模型 / 4 家族 × 2 Harness × 13 case × n=3 = **390 组**。首轮 312 组（deepseek 两档 / qwen / kimi，3 家族）+ 二轮补跑 `glm-5.2` 78 组（zhipu，第 4 家族）；两轮分表呈现、不混算。
- 合计：340 已评分、50 失败（40 runtime 幻觉引用 / 10 工具不可用）；总体均值 **0.7863**；token 653,434（输入 594,493 / 输出 58,941）；`cost_usd=null`（百炼免费额度，无成本字段，不编单价）。
- 首轮：271 已评分、41 失败（34 runtime / 7 工具不可用），均值 0.7752，token 529,231。补跑：69 已评分、9 失败（6 runtime / 3 工具不可用），均值 0.8297。
- 区间：bootstrap B=10000、seed 20261204、百分位法；10 个配置的均值与 95% CI 见 `02-评测汇总.csv`。
- 版本：代码基线 `0f75425`；远端 HEAD `14f2beb`（本地 HEAD 与 `origin/main` 一致，`origin/main..HEAD` 为空，已推送；`0f75425` 之后均为纯文档 / demo manifest 与装配登记小提交，评测代码零差异）；快照 `08-源码快照/aegisloop-runtime-0f75425.zip`。

## 回填逐项核对

| # | 材料 | 回填前口径 | 回填后落点 | 状态 |
| --- | --- | --- | --- | --- |
| 1 | `02-评测汇总.csv` | core-v2，2 模型 × 2 Harness × 8 case × n=1，均值 0.7135 | 10 配置（5 模型 / 4 家族 × 2 Harness）聚合宽表：均值、95% CI、已评分 / 失败、token、成本列 | ✅ 已完成 |
| 2 | `02-评测明细.csv` | 32 组逐条记录 | 390 条逐 run：case、请求模型、resolved 版本、家族、Harness、repeat、状态、分数、token 输入/输出/合计、失败原因 | ✅ 已完成 |
| 3 | `02-评测原始数据.json` | v2 原始载荷 | core-v5 合计 390 条裁剪原始载荷；core-v2 32 组另存 `02-评测原始数据.core-v2-历史.json`，未覆盖丢失 | ✅ 已完成 |
| 4 | `02-评测数据一页纸.pdf` | 含「H2 两个模型 1.0 触顶」「DeepSeek H1 0.4479 / Claude H1 0.4062」等 v2 结论 | 按 v5 结果重算均值与区间，重渲染为 1 页；v2 触顶结论仅以「历史对照」单列小段出现，不直接沿用 | ✅ 已完成 |
| 5 | `00-一页速览.pdf`、`01-系统设计说明.pdf` | 评测规模写「2 模型 / 8 case」 | 更新为 5 模型 / 4 家族 × 13 case × n=3（390 组）；补 bootstrap 与 CI 方法说明；01 保持 14 页 | ✅ 已完成 |
| 6 | `04-复跑指南.md` | 仅校准 / live 复跑步骤 | 补 `make cost-gate`、`make recompute-stats`、`make demo-video-dryrun`、`make demo-video`；测试口径改 591 passed / 1 skipped | ✅ 已完成 |
| 7 | `07-仓库与证据索引.md` | 证据文件索引停在 v2 | 补 `matrix-live-core-v5*.json`、`stats-live-core-v5-all.json`、`family-probe-core-v5.*` 与快照 sha256 条目；基线 `0f75425` / HEAD `14f2beb`（已推送，本地与 origin 一致） | ✅ 已完成 |
| 8 | `05-边界与未做.md` | 「评测」一行写「32 组 live、96 组校准」 | 评测行改 390 组 live（首轮 312 + 补跑 78）；32 组标注为 core-v2 历史口径；偏差表改 n=3、13 case、CI 重叠 | ✅ 已完成 |

## 取数与复算口径

1. live 表由 `make recompute-stats INPUT=docs/evidence/raw/matrix-live-core-v5.json MODE=live` 复算；交付包数字直接取自 `stats-live-core-v5-all.json` 与原始 matrix JSON，未重跑评测、未改评分器、未删失败 case。
2. 分轮口径必须保留：首轮 312 / 补跑 78 / 合计 390；glm-5.2 为后补批次。免费额度无 cost 字段，成本记 `null`，不套自估单价。
3. 第 4+ 家族若后续开通，先跑 smoke 实测失败率再放开全量；任何 403 / 429 立即停，不硬刷。

## 红线（沿用）

- FakeModel / 校准的 1.0 不得写成模型质量结论。
- 不同 resolved 模型版本、不同数据集口径（v2 / v5）不得混算到同一行均值。
- core-v2 32 组仅作历史对照；H2=1.0、$0.165、83,787 token 等旧数字不得出现在 v5 主表或主结论里。
- 代码基线 `0f75425` 已推送；其后 `5689478`、`de4b1ff`、`54fb200`、`a9b82c8`、`011bc66`、`14f2beb` 均为纯文档 / demo manifest 与装配登记提交，代码零评测差异；本地 HEAD 与 `origin/main` 一致。
