# 产物 URI 非法引用的结构化错误反馈修复

日期：2026-12-07｜状态：DONE｜数据集版本：`core-v6`｜范围：runtime 工具入参校验与错误反馈路径

## 1. 缺陷是什么

`research-multistep` 上，模型把检索语料里的文档 id（如 `doc-a1`）当成产物 URI 提交给
`read_artifact`。修复前，该处理器在 URI 不存在时抛出裸 `ValueError`：

```python
# 修复前 benchmark/runners/live_agent.py（原第 160 行）
raise ValueError(f"artifact not found: {uri}")
```

这个异常不是运行时已治理的 `DomainError` 分支：工具执行层只捕获 `Forbidden /
ResourceNotFound / ReconcileRequired / DomainError`，裸 `ValueError` 直接冒泡到
`run_case` 的顶层 `except Exception`，整轮被判为 `FAILED`（`failure_kind=runtime`）。

后果链条：

1. 非法 URI 的那次工具调用**没有**提交任何 `TOOL_RESULT_COMMITTED` 事件，因此不进
   `tool_trace`，事件流里查无此步；
2. 模型在下一轮上下文里看不到任何失败反馈，只拿到一轮硬失败；
3. 同一条错误重复出现，整轮直接终止，没有自纠机会。

### 历史基线（修复前原始记录）

- **core-v6**：`research-multistep × deepseek-v4-pro` 共 6 条全部 FAILED
  （`h1-basic-v1` 3 条、`h2-enhanced-v1` 3 条），`error_preview` 均为
  `ValueError: artifact not found: doc-a1`，分数 0.25。原始文件：
  `docs/evidence/raw/core-v6/matrix-live-core-v6.json`、
  `docs/evidence/raw/core-v6/v6-measured-research-multistep.json`。
- **core-v5**：同类共 7 条（`deepseek-v4-pro` 6 条 + `qwen4-max` 1 条），
  原始文件：`docs/evidence/raw/matrix-live-core-v5.json`。

## 2. 为什么是 runtime 治理问题，而不是模型问题

模型的真实意图是“读回我刚写的报告”，混淆的是两类标识符：检索语料的文档 id
（`doc-a1` 这类）与产物存储的内容寻址 URI（`mem://<sha256-hex>`）。这是典型的
**可自纠的入参错误**：只要运行时把“这不是产物 URI、期望格式是什么、当前已有哪些
产物 URI”作为一次失败的工具结果回传，模型下一轮就有机会改对。

修复前堵死这条路的是运行时自身：

- 入参没有在工具入口做格式/登记校验；
- 错误没有被转成可审计的失败工具事件，而是冒泡成整轮崩溃；
- 反馈通道（transcript / `tool_trace` / 事件流）对模型和审计都不可见。

因此本次修的是 **runtime 可自纠性反馈**，不是模型能力，也不是评分口径。

## 3. 修复方案与分层落点

### 3.1 结构化错误类型

新增 `aegisloop.domain.errors.ToolInputError`（继承 `DomainError`），携带：

- `code`：稳定错误码（`ARTIFACT_URI_REQUIRED / ARTIFACT_URI_INVALID /
  ARTIFACT_URI_NOT_FOUND`）；
- `message`：可读原因；
- `expected_format`：期望格式与获取方式；
- `details`：本次提交的非法值、当前可用产物 URI 列表（截断到 10 条，附总数与是否
  截断标记，避免撑爆上下文）。

`to_payload()` 输出可直接落事件的结构化字典。

### 3.2 工具入口校验

`benchmark/runners/live_agent.py` 的 `read_artifact` 处理器在读取前先校验：

1. 空值 → `ARTIFACT_URI_REQUIRED`；
2. 不以 `mem://` 前缀开头 → `ARTIFACT_URI_INVALID`（明确提示这是文档 id，不是产物
   URI，需先 `write_report` 拿到 `mem://` URI）；
3. 前缀合法但未登记 → `ARTIFACT_URI_NOT_FOUND`。

**校验先于任何存储写入**：非法 URI 路径上不调用 `put`，不产生任何 artifact 条目；
合法 URI 的读回行为与修复前一致。

### 3.3 执行层捕获并提交失败工具事件

`src/aegisloop/execution/runner.py` 的 `_execute_tool` 新增 `ToolInputError`
分支（位于通用 `DomainError` 失败分支之前）：

- 记录一条 `invalid` 工具遥测；
- 提交一条 `EventType.TOOL_RESULT_COMMITTED` 失败工具事件，载荷结构与成功工具事件
  对齐：顶层 `tool` / `error`，`inline.result` 内含 `error` / `message` /
  `input_error`（结构化错误负载）；
- 把该失败结果追加进 transcript，模型下一轮即可读到；
- **不**把任务判为 `TASK_FAILED`，留给模型后续步骤自纠。

该事件与成功工具事件走同一条 `FencedEventStore` 提交链路，因此进事件流、进
`tool_trace`，可被离线归因与审计；不是只写日志、也不是只在终端打印。

### 3.4 没有改动的部分

- 评分逻辑：`score_case` 与 `benchmark/graders/*` 一字未动；
- 未改动 v5 的 390 条记录、v5 plan、面试交付包；
- 未做任何 git 写操作。

## 4. 错误结构（真实复跑 payload）

以下 payload 来自修复后定点复跑的 `read_artifact` 失败工具事件（`tool_trace` 回显体）：

```json
{
  "error": "ARTIFACT_URI_INVALID",
  "message": "'doc-a1' is not an artifact URI: it looks like a document id from the search corpus, not a stored artifact.",
  "input_error": {
    "code": "ARTIFACT_URI_INVALID",
    "message": "'doc-a1' is not an artifact URI: it looks like a document id from the search corpus, not a stored artifact.",
    "expected_format": "mem://<sha256-hex>; write the report first and reuse the artifact_uri returned by write_report",
    "details": {
      "provided": "doc-a1",
      "available_uris": [],
      "available_count": 0,
      "truncated": false
    }
  }
}
```

错误信息保持克制：只给可执行的纠正提示与期望格式，不抛内部实现细节、不带堆栈。

## 5. 单元测试

新增测试位于 `tests/unit/test_live_agent.py`，跟随仓库既有 pytest + asyncio auto
风格，未引入新框架。覆盖三条要求 + 一条端到端自纠路径：

| 测试 | 覆盖点 |
| --- | --- |
| `test_invalid_artifact_uri_raises_structured_error_without_storing` | 非法 URI → 抛 `ToolInputError`，结构化字段齐全；artifact 存储无新增条目 |
| `test_valid_artifact_uri_reads_back` | 合法 `mem://` URI → 正常读回字节数与预览 |
| `test_repeated_artifact_uri_is_idempotent` | 重复提交同一内容/同一 URI → 内容寻址只落一条、URI 不变、不报错、状态稳定 |
| `test_invalid_artifact_uri_commits_failed_tool_event_and_recovers` | 端到端：非法调用进 `tool_trace`（即已提交进事件流）并带结构化负载；模型拿到反馈后写出报告、完成任务 |

pytest 结果（`tests/unit/test_live_agent.py`）：

```text
PASSED tests/unit/test_live_agent.py::test_research_case_commits_tools_and_artifacts
PASSED tests/unit/test_live_agent.py::test_structured_report_requires_exact_fields
PASSED tests/unit/test_live_agent.py::test_partial_tool_chain_scores_a_ratio_not_a_pass
PASSED tests/unit/test_live_agent.py::test_denied_tool_is_recorded_not_swallowed
PASSED tests/unit/test_live_agent.py::test_protocol_parser_rejects_plain_prose
PASSED tests/unit/test_live_agent.py::test_read_document_returns_the_requested_id
PASSED tests/unit/test_live_agent.py::test_invalid_artifact_uri_raises_structured_error_without_storing
PASSED tests/unit/test_live_agent.py::test_valid_artifact_uri_reads_back
PASSED tests/unit/test_live_agent.py::test_repeated_artifact_uri_is_idempotent
PASSED tests/unit/test_live_agent.py::test_invalid_artifact_uri_commits_failed_tool_event_and_recovers
============================== 10 passed in 0.30s ==============================
```

全量 `tests/unit` 通过；相关集成测试（`test_harness_runner` /
`test_tool_idempotency` / `test_benchmark_runner` / `test_artifact_offload` /
`test_prompt_artifact`）通过或按既有约定跳过。`ruff check` 与 `ruff format --check`
对改动文件均通过。

## 6. 定点复跑与自纠率

只允许的 live 调用：`research-multistep × deepseek-v4-pro × 两个 harness × n=1`，
共 2 组；未扩散到其他 case / 模型 / 数据集。

命令：

```text
PYTHONPATH=src:. .venv/bin/python -m benchmark.runners.live_grid \
  --cases research-multistep --models deepseek-v4-pro \
  --harnesses h1-basic-v1,h2-enhanced-v1 --dataset-version core-v6 \
  --repeat 1 --delay 1.0 \
  --out docs/evidence/raw/core-v6/probe/artifact-uri-fix-rerun.json
```

| Harness | 修复前（基线 6 条） | 修复后本次复跑 | 分数 | checks | 说明 |
| --- | --- | --- | --- | --- | --- |
| `h1-basic-v1` | 3/3 FAILED | COMPLETED | 1.0 | `[True, True, True]` | 首次仍误用 `doc-a1`，收到结构化错误后自纠：写出报告并引用 `doc-a1` |
| `h2-enhanced-v1` | 3/3 FAILED | COMPLETED | 0.5 | `[True, False, True]` | 收到错误反馈，但剩余步骤内未补 `write_report`；不再是运行时崩溃，属模型侧未自纠 |

**汇总口径**：

- 修复前：6/6 全部 FAILED，错误均为 `ValueError: artifact not found: doc-a1`；
- 修复后：2 组中 **0 组 FAILED**；**自纠成功 1/2（50%，n=1 探针口径）**；
- 未自纠的 1 组（h2）：模型利用了错误信息但未完成报告步骤，按模型局限如实记录，
  未为重跑好看而重试；
- 复跑文件中**未出现** `artifact not found` 之外的其他报错；两条记录
  `error_preview` 均为 `null`，无 quota / provider 类基础设施失败。

## 7. 对历史数字的影响边界

- **历史分数不回改**：v5 / v6 已落库记录与已公布均值保持原样，本次修复不追溯重算。
- 这是 **runtime 可自纠性改进**，不是评分放宽：判分规则（`score_case` /
  `rubric_v6`）未动；修复后分数若上升，来自模型在可见反馈下完成了更多可观测步骤，
  而不是阈值或标准变松。
- 严格口径仍是模型比较的唯一合法口径；本次定点重跑只用于观察自纠率，**不用于更新**
  任何已公布的网格均值、排名或简报数字。
- 事件内容变化会改变 `state_hash`（既有预期行为）：新提交的失败工具事件进入事件流，
  基于事件重放的状态哈希相应变化，不影响历史已落库记录。

## 8. 改动文件清单

| 文件 | 改动摘要 |
| --- | --- |
| `src/aegisloop/domain/errors.py` | 新增 `ToolInputError`：错误码 / 可读原因 / 期望格式 / 详情负载与 `to_payload()` |
| `src/aegisloop/infrastructure/artifacts.py` | `InMemoryArtifactStore` 新增 `list_uris()`（按登记顺序返回 URI，空存储不抛错） |
| `benchmark/runners/live_agent.py` | `read_artifact` 入口三段校验并抛 `ToolInputError`；错误负载带可用 URI 样本；不产生非法 artifact |
| `src/aegisloop/execution/runner.py` | `_execute_tool` 捕获 `ToolInputError`：提交失败 `TOOL_RESULT_COMMITTED` 事件进事件流与 transcript，不判整轮失败 |
| `tests/unit/test_live_agent.py` | 新增 4 条测试（三条要求 + 端到端自纠路径） |

## 9. 产物路径

- 本证据文档：`docs/evidence/artifact-uri-validation.md`
- 定点复跑原始文件：`docs/evidence/raw/core-v6/probe/artifact-uri-fix-rerun.json`
