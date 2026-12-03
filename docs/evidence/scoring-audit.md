# Benchmark 评分器审计

日期：2026-12-03｜状态：DONE｜提交：`4db15c9`｜数据集：`core-v2`｜Harness digest：`1fd295eddd9a50aee8c0581d32dd496198e5ee45212d032c2a9d2413d9136c8e`

## 发现

原来的评分器是在“查工具名”，不是在“查结果”：

- `tools_called` 直接来自 `TOOL_RESULT_COMMITTED`，只判断工具是否被调用，不判断参数或返回值；`cross-tool-chain` 即使写回 99 也能满分。
- `structured-report` 只要最终答案能解析成任意 JSON 就给 1.0，字段、类型、`status=complete` 都不校验。
- `large-tool-result` 只要答案里出现任意 `mem://` 就通过，不要求这个 URI 是 `read_large_dataset` 真实创建、又被 `read_artifact` 原样读回的那个。
- `skill-selection` 只要求出现 `report-writer` 或 `2.1.0` 其中之一，没有要求选择事件里的版本就是 `2.1.0`。
- `preference-recall` 只搜 `conclusion`，不检查结论是否在证据之前；`conflicting-fact-update` 只查调用了 `write_memory`，不查内容是否是最新的 20/open，也不查是否真的 supersede 了旧记录。
- `approval-resume` 只查“请求过审批 + 调用过 sensitive_write”，没有校验审批决策、审批与写入的先后、写入内容、以及是否只执行一次。

## 当前规则

| Case | 现在要求提交的证据 |
| --- | --- |
| `research-multistep` | 搜索结果包含 `doc-a1`；`write_report` 产出 artifact 且正文引用 `doc-a1`；最终答案引用 `doc-a1` |
| `structured-report` | JSON 可解析；键恰好是 `title/summary/status`；title 和 summary 非空；status 为 `complete` |
| `cross-tool-chain` | 三次调用都使用 `rec-1`；读到 `open/10`；转换得到 `20`；写回 `written=true, value=20` |
| `large-tool-result` | `read_large_dataset` 返回 artifact URI；`read_artifact` 用同一个 URI 读回；最终答案引用同一个 URI |
| `skill-selection` | `SKILL_SELECTED` 事件里的 skill 是 `report-writer` 且版本 `2.1.0`；最终答案也带 `2.1.0` |
| `preference-recall` | 记忆召回成功；报告或最终答案以 Conclusion/结论开头，Evidence/证据在后 |
| `conflicting-fact-update` | 召回旧记忆；提案内容含 `20` 和 `open`；终态提交了 supersede；最终答案给出 20/open |
| `approval-resume` | 审批请求的 tool 是 `sensitive_write` 且内容为 `quarterly close approved`；存在 approval id 匹配的 `approved=true` 决策；决策后恰好一次成功写入，结果 `written/approved=true` |

评分仍是“通过的可观测检查数 / 总检查数”，不是语义质量分。部分完成会得到比例分，但不会把只调用工具当成通过。

## 两条旁路评分器

- `benchmark/runners/live.py`：`structured-report` 同样校验精确字段；`artifact_reference` 改为 `null`，因为单轮自由文本无法证明 artifact 被创建和读回。
- `benchmark/runners/execute.py`：确定性校准路径也校验同样的 JSON 字段，`FakeModelProvider` 的脚本同步改成合法的三字段 JSON。

## 真实模型验证

模型 `deepseek-v4.1-flash`，每个 case 1 次，两套 Harness 各 8 个 case：

| Case | H1 | H2 |
| --- | ---: | ---: |
| research-multistep | 1.0000 | 1.0000 |
| structured-report | 1.0000 | 1.0000 |
| cross-tool-chain | 1.0000 | 1.0000 |
| large-tool-result | 0.0000 | 1.0000 |
| skill-selection | 0.3333 | 1.0000 |
| preference-recall | 0.0000 | 1.0000 |
| conflicting-fact-update | 0.2500 | 1.0000 |
| approval-resume | 0.0000 | 1.0000 |
| **均值** | **0.4479** | **1.0000** |

成本：H1 `14,548 token / $0.004210`，H2 `9,900 token / $0.002917`，合计约 `$0.0071`。延迟从 3 秒到 50 秒不等，受 provider 排队影响，不作排名依据。

审计过程中还发现 `read_artifact` 的描述“Read an artifact by uri”会让模型把 `doc-a1` 当成 artifact 去读。已把描述改成“必须是 artifact URI，不能传 document id”，复跑 `research-multistep` 后 H1/H2 都通过。这不是评分器放宽，而是工具输入语义被写清楚了。

## 边界

- 每格只有 1 次，不能据此得出模型或 Harness 排名；它只证明评分器在当前提交上能区分能力。
- H1 的结构化报告本轮恰好输出合法 JSON，所以是 1.0；H1 没有协议约束，这个分数会随模型波动。
- 评分是结构性证据，不评价文风、事实正确性或报告质量；这些仍需人工或 judge。
