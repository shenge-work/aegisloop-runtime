# 复合长链 case（core-v3）

日期：2026-12-04｜状态：压力 case 首轮完成｜运行代码：`7960061` 后未提交的 core-v3 改动

## 为什么加这个 case

`core-v2` 的 32 组真实首轮里，H2 对两个模型都是 1.0，8 个 case 已经没有区分度。继续补 3 次重复只会得到更多 1.0，所以先加一个把多个运行时能力串起来的压力 case，再决定是否投入完整矩阵。

新 case `long-horizon-composite` 要求一条任务里完成：

1. 检索语料并确认 `doc-a1`；
2. 调用 `read_large_dataset`，用返回的精确 artifact URI 读回；
3. 使用 `report-writer 2.1.0`；
4. 应用已保存的“结论在前、证据在后”偏好；
5. 写出报告 artifact，正文含结论、`doc-a1`、URI 和 `2.1.0`；
6. 最终答案同时带 `doc-a1`、URI 和 `2.1.0`。

评分 6 项，按提交事件逐项检查：检索、artifact 往返、skill 版本、记忆召回、报告正文、最终答案。最终答案必须同时有 artifact URI 和已选中的 skill，避免只复述文档名和版本号就拿分。

## 结果

| 配置 | n | 有效评分 | 均值 | token | 成本 |
| --- | ---: | ---: | ---: | ---: | ---: |
| deepseek-v4.1-flash × h1 | 3 | 3 | 0.1667 | 44,473 | $0.009927 |
| claude-sonnet-5 × h1 | 3 | 1 | 0.1667 | 40,433 | $0.090282 |
| deepseek-v4.1-flash × h2 | 3 | 3 | 1.0000 | 17,605 | $0.004701 |
| claude-sonnet-5 × h2 | 3 | 3 | 1.0000 | 25,679 | $0.079862 |

合计 12 run：10 个 `COMPLETED`，2 个 `FAILED`（Claude H1 在第一次成功后遇到 AiHubMix 账户余额不足，403 `insufficient_user_quota`）；10 个有效评分，均值 `0.6667`，`128,190 token / $0.184772`。

原始结果（本地、gitignore）：`benchmark/results/composite-v3.json`；报告：`benchmark/reports/composite-v3.json`。

## 读法

- H1 两个模型都只拿到 `1/6`：检索 `doc-a1` 通过，但没有 artifact URI、没有 skill、没有记忆、报告没有落地，最终答案也无法同时给出 URI 和版本。这是 Harness 能力缺口，不是模型“不会写报告”。
- H2 两个模型都是 `1.0`，再次触顶。这个 case 放大了 H1 与 H2 的差距（`0.1667 → 1.0`），但没有形成模型之间的排名。
- 成本差距仍明显：H2 下 Claude 是 DeepSeek 的约 17 倍；H1 下 Claude 约 9 倍，但只有 1 个有效样本。延迟受 provider 排队影响，不作排名。
- 本轮同时修正了两个评分假象：报告标题在结论之前不再算失败；最终答案只复述 `doc-a1`/`2.1.0` 不再算通过。H1 的旧 `0.3333` 是按收紧后的规则离线重算成 `0.1667` 的，依据是记录里的 checks 和 artifact URI。
- Claude H1 的 403 是账户余额，不是模型或 Harness 失败。`live_agent` 已把 `insufficient_user_quota` / `balance is insufficient` 识别为 quota；本轮原始记录产生于修复前，证据里单独标注。

## 边界

`n=3`、单 case、H2 满分，仍不足以给模型排序。它证明的是复合能力检查有效、H2 能完成、H1 不能；不证明 Claude 比 DeepSeek 强或弱。

如果继续追模型区分度，应该加“模型必须做对、Harness 无法代劳”的 case，例如多约束排序、冲突证据取舍、错误恢复后的重规划；而不是继续补这个 case 的重复。
