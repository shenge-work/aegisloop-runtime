# ADR 0008: 基准记忆写入是终态提案，不是模型直写

- 状态：已采纳
- 日期：2026-12-03

## 背景

H2 的 `conflicting-fact-update` 一直用合成工具表示“模型发起记忆更新”：

```python
async def write_memory(arguments):
    return {"stored": True, "superseded": True}
```

它没有碰真实 `MemoryService`，所以这个 case 只能证明模型会调用一个名字叫 `write_memory` 的工具，不能证明运行时真的写入了新事实、旧事实真的被取代。

直接把 handler 接到 `MemoryService.remember_episodic` 又会撞上两条已采纳的约束：

- ADR 0006 第 5 条：记忆由控制面在 `TASK_SUCCEEDED` 后派生，不给模型 `remember` 工具；
- `docs/technical-plan.md` §27.1：模型不获得 `remember` 工具，唯一写入来源是任务终态。

这两条约束保护的是生产运行时：模型的输出不能直接变成长期记忆，否则一次被诱导的回答会永久污染后续召回。基准要测“冲突事实更新”，不能靠取消这条保护来测。

## 决策

1. **生产运行时不变。** `TaskRunner`、生产 MCP 注册表、API 仍不暴露 `remember` / `write_memory`；生产写入仍只发生在 `TASK_SUCCEEDED` 之后。
2. **基准的 `write_memory` 只写提案。** H2 的 handler 把 `content` 和调用时的 `last_event_seq` 放进本 case 的内存提案队列，返回 `{"queued": true, "commit_at": "task_terminal"}`；此时 `MemoryService` 没有新记录。
3. **终态统一提交。** 只有任务到达 `TASK_SUCCEEDED`，benchmark 才把提案交给真实 `MemoryService.remember_episodic`，`source_task_id` / `source_event_seq` 指向提案发生的事件；已有 active episodic 记录通过 `supersedes` 标为被取代，旧记录正文保留，形成 lineage。
4. **失败即丢弃。** `TASK_FAILED`、`TASK_CANCELED`、`WAITING_APPROVAL` 未终态时不提交提案；提案不是“已经写入”，只是待审输入。
5. **结果标记模式。** 每条 H2 结果写 `memory_write_mode="terminal_proposal"`，冲突 case 的评分新增“真实写入存在”这一检查，避免只凭工具名得分。
6. **作用域仅限 benchmark。** 该例外不进入生产 handler，也不作为未来“模型主动记忆”的产品许可；如果以后生产要开这个口，必须另立 ADR 重新论证身份、授权与污染风险。

## 备选方案

- **继续用合成桩**：改动最小，但 case 的证据强度不变，不能声称“真实记忆写入”。
- **直接接 `MemoryService`**：最直观，但模型的一次工具调用立即改变长期记忆，违反 ADR 0006，且任务失败也会留下脏数据。
- **把工具改名 `propose_memory`**：语义更准，但会改掉 case 的声明工具与既有报告口径；本轮保留名字，用返回值明确它只是提案。

## 后果

- H2 冲突 case 现在验证的是“模型提出更新 → 运行时在成功终态提交并形成 supersede 链”，不是“模型直接写库”。
- 提案在任务失败时不会落库；这比直接写更接近生产控制面，但也意味着 case 必须真正跑到成功终态才能得分。
- 基准报告多一个 `memory_write_mode` 字段；既有 H1 结果为 `null`，H2 结果为 `terminal_proposal`。
- 生产运行时仍没有 `remember` 工具；这条不变量没有因为基准而放宽。
