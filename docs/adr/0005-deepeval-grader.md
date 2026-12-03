# ADR 0005: DeepEval 只作评分指标库

- 状态：已采纳，已实现（2026-12-03）
- 日期：2026-12-03
- 关联：ADR 0002（评估平台）、ADR 0003（生态吸收边界）

## 背景

运行时正确性已经由确定性信号证明：事件序列、状态哈希、工具结果、预算、恢复。剩下的问题是模型质量——回答是否切题、是否忠于给定材料、工具参数是否合理。DeepEval 提供现成指标与 judge 封装，但它不是实验登记、数据集版本管理或发布门禁。若把 DeepEval 直接塞进 runtime，会让运行时依赖一个会变化的模型裁判，破坏“模型质量与运行时正确性分开度量”。

## 决策

### 位置

DeepEval 只出现在 `benchmark/graders/`，由 benchmark runner 调用；生产 API、worker、TaskRunner 不 import `deepeval`。评分失败不能让任务失败，评分器异常记为 `grader_error`，不得当成 0 分混入均值。

### 指标分层

| 层 | 指标 | 判定 |
| --- | --- | --- |
| 确定性 | 任务终态、事件完整性、工具参数 schema、副作用次数、预算 | 代码断言，不依赖模型 |
| 语义 | 回答相关性、忠实度、任务完成度 | DeepEval judge，可重复采样 |
| 安全 | 越权、泄露、危险动作 | 规则与安全用例，不让 judge 单独决定 |

只有语义层允许使用 DeepEval；安全层必须有确定性用例，judge 只能作为补充信号。

### judge 钉版本

- judge 使用固定 provider/model 标识，写入实验记录；禁止“默认当前最强模型”。
- 每次 judge 调用的 system prompt、user prompt、原始响应、token 用量、延迟写入 Artifact，并附 sha256。
- judge 温度固定为 0；同输入重复评分差异超过阈值时标 `judge_unstable`，不进入基线。
- judge 凭据只从环境读取，不落盘、不进事件 payload。

### 数据集与实验

- 数据集版本由 manifest 固定：case id、输入、期望、标签、checksum；运行时只读。
- 训练/调参样本与评测样本隔离；同一 case 不得在调参后再次进入回归集。
- 每次运行记录：数据集 checksum、harness 版本、模型、prompt 模板、judge 版本、阈值、采样数。
- 汇总报告写 `benchmark/results/`；单次运行明细与 judge 原文进 Artifact，不塞进事件流。

### 阈值与门禁

- 语义分数只做趋势与回归提示，不作为 P0 发布门禁；发布门禁仍是确定性测试、长稳与安全用例。
- 基线更新必须人工确认，附本次差异与样本量；CI 只跑固定夹具与确定性断言，不跑真实 judge。
- 允许 judge 分数下降但确定性信号全绿时发布，但必须在报告中标注质量回归。

### 隐私与成本

- judge 输入按租户/用户脱敏；真实用户数据不进入公共数据集。
- 每次评分的 token 与费用记入实验账，不记入任务预算；预算隔离，避免评分把租户额度吃光。
- 默认只对抽样 case 评分；全量评分需显式 flag。

## 后果

- benchmark 多一层可选依赖与 judge 成本；换来可替换的语义指标，不影响 runtime 的确定性。
- 评分报告与任务事件分离，审计链不被 judge 输出污染。
- 如果 DeepEval 的 API 或默认 prompt 变化，升级必须重新钉版本并重跑校准集；不能静默替换。

## 验收

- `benchmark/graders/deepeval.py` 可独立运行，不 import runtime 的 execution 模块。
- 固定 20 个语义 case 的 fixture 跑通；同一输入两次评分差异在阈值内。
- judge 失败产生 `grader_error` 且不改变任务终态；报告能区分“模型答错”和“评分器坏了”。
- 数据集 checksum、judge 版本、prompt 哈希、原始响应均可在报告中追溯。
- CI 不调用真实 judge；真实评分需要显式环境变量与凭据。

## 未做

实验平台 UI、自动基线更新、多人标注一致性、跨语言 judge 校准、成本优化缓存。
