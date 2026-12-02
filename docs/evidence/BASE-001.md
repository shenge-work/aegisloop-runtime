# BASE-001 — Python 3.12 基线验证

日期：2026-12-02
提交基线：85a5803（仅代码基线；本轮文档变更尚未提交）

```text
$ .venv/bin/python --version
Python 3.12.14

$ make lint
.venv/bin/ruff check src benchmark tests
All checks passed!
.venv/bin/ruff format --check src benchmark tests
54 files already formatted

$ make test
.venv/bin/pytest
.........................                                                [100%]
25 passed in 1.04s

$ make matrix
PYTHONPATH=src:. .venv/bin/python -m benchmark.runners.matrix
Wrote 96 planned runs to benchmark/results/matrix-plan.json
plan_digest=fbda977966c575cac307725c9ce20e2894b811d8f625dfc336174da18ee80dce
```

结论：静态检查、现有 25 个测试和矩阵生成通过。矩阵全部为 PLANNED，不是模型质量或可靠性结果；本记录不证明 PostgreSQL、Worker 恢复、MCP、长期记忆或 30min+ 能力。
