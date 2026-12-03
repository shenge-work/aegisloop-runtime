# 真实模型矩阵首轮（32 组）

日期：2026-12-04｜状态：首轮完成，3 次重复未执行｜运行提交：`4db15c9`

## 口径

- 数据集 `core-v2`，Harness digest `1fd295eddd9a50aee8c0581d32dd496198e5ee45212d032c2a9d2413d9136c8e`。
- 2 个模型：`deepseek-v4.1-flash`、`claude-sonnet-5`。
- 2 套 Harness：`h1-basic-v1`、`h2-enhanced-v1`。
- 8 个 core case，每格 1 次，共 32 次；无失败、无 incomplete、无配额阻塞。
- 评分是已审计的结构性检查：记录值、artifact URI 往返、skill 版本、审批决策与唯一写入、memory supersede、JSON 字段。

## 结果

| 配置 | 均值 | token | 成本 | 单 case P50 合计 |
| --- | ---: | ---: | ---: | ---: |
| deepseek-v4.1-flash × h1 | 0.4479 | 14,548 | $0.004210 | 95.6s |
| deepseek-v4.1-flash × h2 | 1.0000 | 9,900 | $0.002917 | 132.4s |
| claude-sonnet-5 × h1 | 0.4062 | 45,875 | $0.112150 | 78.8s |
| claude-sonnet-5 × h2 | 1.0000 | 13,464 | $0.045720 | 98.9s |

总体：32 次全部 `COMPLETED`，均值 `0.7135`，合计 `83,787 token / $0.164997`。

## 读法

- H2 对两个模型都是 1.0：memory、skills、artifact offload、approval 都打开后，这 8 个 case 已经没有区分度。**H2 已触顶，继续跑 3 次重复只会得到更多 1.0。**
- H1 下两模型只差 `0.0417`（DeepSeek 0.4479 vs Claude 0.4062），每格只有 1 次，不能当模型优劣结论。
- Claude 在 H1 的 `research-multistep` 是 `0.6667`：检索和报告通过，但最终答案没有引用 `doc-a1`。这是模型行为差异，不是评分器误判。
- 成本差距明显：H2 下 Claude 是 DeepSeek 的约 15.7 倍（$0.045720 vs $0.002917），H1 下约 26.6 倍。延迟受 provider 排队影响，不作排名。
- Harness 的贡献远大于模型差异：同一模型从 H1 到 H2 提升 `0.5521`（DeepSeek）和 `0.5938`（Claude）。

## 结论与下一步

这轮证明评分器和矩阵入口可用，也暴露了当前 case 集的天花板：H2 太容易，无法区分模型。若直接补到 96 组，64 个新增 run 大部分是重复的满分。

建议先加有区分度的 case 或 Harness 压力项，例如更长工具链、错误恢复、上下文压缩、跨轮审批中断，再决定是否投入完整 96 组。当前 32 组仅作为方向性基线，不出模型排名。

原始结果（本地、gitignore）：`benchmark/results/matrix-live-32.json`；报告：`benchmark/reports/matrix-live-32.json`。

后续 `core-v3` 复合压力 case 见 `docs/evidence/composite-v3.md`：它把 H1 压到 `0.1667`、H2 仍为 `1.0`，但没有形成模型排名。
