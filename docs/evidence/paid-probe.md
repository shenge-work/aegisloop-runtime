# 付费模型探针 · deepseek-v4.1-flash

日期：2026-12-03 23:10–23:20（Asia/Shanghai）｜状态：通道可用，质量探针失败

## 目的

免费额度被账户级 429 卡死后，按用户选择切付费模型。先发一次最小请求，再只跑 1 个 case 的 H1/H2 对照，确认三件事：付费通道是否可用、单次成本是否能被记录、失败是否来自模型而不是管道。

## 通道探针

```bash
LLM_MODEL=deepseek-v4.1-flash make check-provider
```

结果：`ok=true`，实际模型 `deepseek-v4-1-flash-260910`，138 token，2409.9ms，返回 `pong`。说明网络、密钥和付费路由都正常。

## Case 探针

case：`cross-tool-chain`（顺序调用 `read_record` → `transform_record` → `write_record`），每个 harness 只跑 1 次。

| Harness | 状态 | 分数 | 步数 | 事件 | token | 成本（USD） | 延迟 | 失败原因 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| h1-basic-v1 | FAILED | 0.0 | 1 | 5 | 365 | 0.000143 | 5593ms | `read_record` 缺必填 `id` |
| h2-enhanced-v1 | FAILED | 0.0 | 1 | 6 | 454 | 0.000194 | 3544ms | `read_record` 缺必填 `id` |

同一天更早的两次 H2 运行：一次 `0.3333`（`read_record` 成功，`transform_record` 多传 `operation`），一次 `0.0`（`read_record` 缺 `id`）。同一个模型、同一 case、同一 harness，结果不稳定；这说明后续矩阵必须保留重复，不能用单次结果下结论。

## 成本口径

- 运行时间处于 AIHubMix DeepSeek V4.1 Flash 空闲时段，使用页面单价：输入 `$0.155/M`、输出 `$0.62/M`；来源写在每条 run 的 `pricing.source`。
- 两条计费 run 合计 **$0.000337**。探针总量（含未计价的早期重跑）不到 1 美分，实际扣费以账单为准。
- `cost_usd` 之前一直是 `null`，因为 `live_agent` 没有把单价传给 provider；本次已补 `--input-usd-per-million` / `--output-usd-per-million`，并把单价与来源写进结果。

## 结论

1. 付费模型通道成立，成本可以被记录。
2. 这个便宜模型在当前受控工具 schema 下不稳定，`cross-tool-chain` 的 H1/H2 都没有跑通；不能据此说“H2 更好”或“模型更差”，样本只有 1 个 case。
3. 全量 96 组矩阵可以跑，但需要接受该模型可能大量失败；是否换更强模型或先扩 case，需要单独决定。

## 后续：case 清晰化后复跑

`core-v2` 修掉目标歧义并把工具 JSON Schema 放进 system prompt 后，同一模型、同一 case 的 H1/H2 都变成 `1.0`，都完成三步工具链。详见 `docs/evidence/case-clarity.md`。这证明修复前的主要失败来自输入与 schema 不可见，而不是模型完全不会用工具。
