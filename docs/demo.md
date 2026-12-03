# 演示

一个通用研究任务，五个镜头，不用浏览器、不手工改数据。每个镜头都启动真实的
`python -m demo.worker` 进程；恢复镜头在提交两条事件后用 `os._exit(137)` 杀掉它，
再重启。

## 运行

```bash
make db-up          # embedded PostgreSQL + pgvector, once
make demo           # prints a JSON summary
```

或逐步执行：

```bash
URL="$(.venv/bin/python scripts/dev_db.py --url-only)"
AEGISLOOP_DATABASE_URL="$URL" PYTHONPATH=src:. .venv/bin/python -m demo.run_demo
```

## 五个镜头

1. **normal**——单任务提交 `TASK_CREATED`（启用 RBAC 时随后追加一条 `AUTHZ_DECISION`）、三次模型决策与两条工具结果，每次模型调用前各有
   一条 `PROMPT_RENDERED`（正文外置 Artifact）；事件序号连续无空洞。`write_report` 把简报存为
   Artifact；读回来得到与源文完全一致的文本。
2. **recovery**——第二次运行在提交两条 Worker 事件后死亡。它的租约过期，reaper 把 attempt
   放回队列，新进程重放已提交前缀并跑完。归一化状态哈希等于未中断的参考运行。
3. **cross-tenant**——属主读取 Artifact 成功；另一个用户与一个未知 URI 都得到
   `ResourceNotFound`，且无法区分这两种情况。
4. **duplicate-effect**——同一幂等键两次调用 `write_report`；两次返回同一信封，存储层只记录
   一次调用。
5. **approval-gate**——`write_report` 缺少 `APPROVED` 记录时，Worker 以退出码 3 结束，
   不产生 Artifact，且只执行了读工具。

## 预期摘要

```json
[
  {"shot": "normal", "event_seqs": "连续无空洞（含 3 条 PROMPT_RENDERED）", "model_calls": 3, "tool_calls": 2, "artifact_matches": true},
  {"shot": "recovery", "crashed_after_events": 3, "final_events": 6, "seqs_gap_free": true, "state_hash_matches_reference": true},
  {"shot": "cross-tenant", "owner_read": true, "intruder_denied": 2},
  {"shot": "duplicate-effect", "responses_equal": true, "attempt_count": 1},
  {"shot": "approval-gate", "worker_exit": 3, "artifact_created": false}
]
```

`task_id`、Artifact URI 与哈希每次运行都不同；上面的断言不变。

## 测试

```bash
pytest tests/integration/test_end_to_end_demo.py -q
```

该套件对真实数据库跑完五个镜头约十秒，大部分时间在等崩溃的租约过期。

## 外部 SIGKILL

`make kill-demo` 启动一个在提交两条事件后暂停的 Worker，从外部用 `SIGKILL` 杀掉它，
等待租约过期、reaper 回收 attempt，再重启 Worker，断言六条无空洞事件且归一化哈希与
未中断的参考运行一致。被杀进程返回 `-9`；证据见 `docs/evidence/D10-002.md`。
