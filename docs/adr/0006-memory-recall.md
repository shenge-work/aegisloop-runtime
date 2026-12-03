# ADR 0006: 记忆召回钉版事件

- 状态：已采纳
- 日期：2026-12-03

## 背景

长期记忆在 D6 已经有表、写入门槛与遗忘墓碑，但运行时没有调用点：`ContextBuilder` 接受 `memory` 参数却无人传值，模型看不到任何记忆。把召回接进循环会引入一个新的可重建性问题：

- 同一段事件前缀，如果每次重建 prompt 都重新查记忆库，库内容变化（新增、冲突更新、遗忘）会让渲染哈希变化；
- 已有 `PROMPT_RENDERED` 只记录哈希，不记录被注入的记忆文本，重放无法还原模型当时看到的字节；
- 嵌入模型可以从 8 维占位换成真实模型，两个向量空间不能混用。

A2 的“同一前缀 → 同一渲染哈希”契约不能因为记忆而失效。

## 决策

1. **新增记账事件 `MEMORY_RECALLED`**，在 `PROMPT_RENDERED` 之前提交。payload 含 `step_seq`、`query_sha256`、`embedding_model`、`embedding_dim`、`items[]`（id、内容 sha256、实际注入文本）与 `chars`。
2. **事件不进入 `TaskState`**，只推进流位置；与 `CHECKPOINT_WRITTEN`、`PROMPT_RENDERED`、`AUTHZ_DECISION` 同属记账事件，`state_hash` 与既有基线不变。
3. **重放读事件，不重新查库。** 重建某一步的 prompt 时使用该步 `MEMORY_RECALLED.items[].content`，召回顺序与截断都已被钉住。
4. **注入与落账同源。** 记忆文本先过 `redact_text` 再进入 prompt 和事件；事件存储层的 payload 脱敏作用于同一字符串，避免“prompt 有密钥、事件被替换”。
5. **写入不走模型。** 记忆由控制面在 `TASK_SUCCEEDED` 后从 `goal + final answer` 派生，`(task_id, event_seq, kind)` 先查后写；不给模型 `remember` 工具。
6. **向量空间按模型隔离。** `memory_records` 增加 `embedding_model` / `embedding_dim`；查询按当前模型过滤，旧 8 维行标为 `legacy-8` 且不参与新召回。

## 后果

- 每一步模型调用多一条事件，事件量随步数线性增加；步骤上限内可接受。
- 召回文本会在事件日志中保留一份（已脱敏），这是重放可还原的必要代价。
- 记忆写入失败不会让已成功的任务回滚；记忆是派生数据，可重建但允许缺失。
- 语义召回质量不由单测证明；默认 `hash-v1` 只是词法相似度，真实语义需要 `openai` 模式与人工抽样。
- 本决策不改变“授权不在模型手里”：模型只能被动接收召回结果，不能写记忆、不能跨用户召回。
