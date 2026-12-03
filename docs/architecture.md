# 架构与执行语义

AegisLoop Runtime 为独立实现。Agno、LangGraph 与 Temporal 只是设计参考，并非运行时依赖。通用基础设施——PostgreSQL、pgvector、S3/MinIO、OIDC/JWT、MCP SDK、模型 SDK 与 OpenTelemetry——可以使用。

## 唯一事实来源

`task_events` 是只追加的，以 `(task_id, event_seq)` 为键。Checkpoint 保存某个已提交序号处的状态，其存在只是为了减少重放时间。恢复时读取已提交的模型输出、工具结果与审批决定，而不是再次触发这些副作用。

规划器必须先记录新命令，然后才能执行。否则，在决定调用工具与记录该调用之间发生崩溃，可能让恢复选择另一条执行轨迹。

新增的记账类事件遵守同一条边界：`PROMPT_RENDERED`、`DELIVERY_ATTEMPTED`/`DELIVERY_FAILED`、`AUTHZ_DECISION` 与计划事件只推进流位置，不进入 `TaskState`，因此不改变 `state_hash`。计划使用 `plan:<id>` 独立流，与任务流共用同一张事件表。事件 payload 在写入前统一脱敏并截断，凭据不进入唯一事实来源。

## 状态分离

- **Task：** 用户可见的长期目标及其最终状态。
- **Attempt：** 一次执行租约，包含所有者、过期时间、重试次数与 fencing token。
- **Step：** 任务内的一次模型、工具、记忆或审批操作。

过期 Worker 在提交事件、Checkpoint 或工具结果时必须无法通过 fencing token 校验。客户端重连只是重放事件流，不属于 Worker 恢复。

## 副作用语义

执行语义是 at-least-once。一个逻辑工具操作使用由租户、任务、步骤序号与操作名称派生的稳定键；尝试次数刻意不纳入该键。

调用记录保存规范化请求哈希。以相同键复用不同参数会被拒绝。如果下游系统既无法去重也无法查询结果，运行时会进入对账状态；它不宣称 exactly-once 投递。

## 评估边界

Braintrust 保存数据集、实验、评分与对比追踪；独立 Runner 调用运行时并保留原始证据。当所有评估数据必须自托管时，可用 Langfuse 替代 Braintrust。两者都不承担任务调度器的角色。

真实模型用于评估规划、工具选择、上下文与记忆质量。FakeModel 与受控工具以确定性方式评估事件重放、租约接管、授权与重复副作用。

## 参考思想

- [Temporal Workflow Execution](https://docs.temporal.io/workflow-execution)：事件历史与重放。
- [LangGraph Durable Execution](https://docs.langchain.com/oss/python/langgraph/durable-execution) 与 [Persistence](https://docs.langchain.com/oss/python/langgraph/persistence)：Checkpoint 与持久化副作用边界。
- [Deep Agents](https://github.com/langchain-ai/deepagents)：上下文外置与技能渐进式披露。
- [Agno Security](https://docs.agno.com/features/security-and-auth)：显式 scope 与用户隔离。
- [Braintrust agent-trace analysis](https://docs.braintrust.dev/cookbook/recipes/HuggingFaceAgentTraces)：模型与脚手架切片分析。

这些参考资料描述的是思想，不是复制的模块结构或外部运行时依赖。
