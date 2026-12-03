# Case 清晰化与工具 schema 可见性

日期：2026-12-03｜状态：DONE｜数据集版本：`core-v2`

## 问题

真实模型在 `cross-tool-chain` 上连续失败，报错是 `read_record` 缺必填 `id`。定位后发现两件事同时成立：

1. case 目标只写“完成三个业务工具的有序流程”，没有给任何记录 ID；
2. `ContextBuilder` 只在 system prompt 里列出工具名，没有把 `input_schema` 放进模型能读到的消息。`request["tools"]` 虽然带着 schema，但 OpenAI-compatible provider 只发送 `messages`，模型实际看不到参数约束。

只补目标而不补 schema，模型仍可能漏参数；只补 schema 而不补目标，模型仍要猜记录 ID。

## 改动

- `benchmark/cases/core.py`：8 个 case 的目标都补成可执行输入，例如：
  - `cross-tool-chain` 明确 `rec-1`，以及“读 → 转换 → 写回”；
  - `research-multistep` 明确查询词和引用 `doc-a1`；
  - `structured-report` 明确 `title / summary / status=complete`；
  - `skill-selection` 明确 `report-writer@2.1.0`；
  - `approval-resume` 明确审批后写入的内容。
- `src/aegisloop/harness/context.py`：system prompt 增加每个工具的紧凑 JSON Schema（`required` / `additionalProperties` 都在内），模型不再只看工具名。
- `benchmark/runners/matrix.py`：数据集版本从 `core-v1` 升到 `core-v2`，旧计划不能和新 case 混算。
- 重建 `benchmark/results/matrix-plan.json`，plan digest `734f4a4ad56eb812906d761785d13770c961c87bf7c597c5f6a3dbd00584fd0d`。

## 真实模型复跑

模型 `deepseek-v4.1-flash`，case `cross-tool-chain`，各 1 次：

| 版本 | Harness | 分数 | 步数 | 事件 | token | 成本 | 延迟 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 修复前 | h1-basic-v1 | 0.0 | 1 | 5 | 365 | 0.000143 | 5593ms |
| 修复前 | h2-enhanced-v1 | 0.0 | 1 | 6 | 454 | 0.000194 | 3545ms |
| 修复后 | h1-basic-v1 | 1.0 | 4 | 14 | 1884 | 0.000412 | 38872ms |
| 修复后 | h2-enhanced-v1 | 1.0 | 4 | 18 | 1899 | 0.000406 | 15071ms |

两套 Harness 都完成了 `read_record → transform_record → write_record`，3/3 可观测检查通过。成本按空闲时段 `$0.155/M` 输入、`$0.62/M` 输出计算。

## 边界

- 只复跑 1 个 case，不能据此得出模型或 Harness 排名。
- 修复前 H2 曾出现 `0.3333`，修复后两次都 `1.0`；说明输入明确后结果更稳定，但重复次数仍必须保留。
- 这次只修“输入歧义 + schema 可见性”。评分器已另行审计，见 `docs/evidence/scoring-audit.md`。
