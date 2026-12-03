# P1 DeepEval 评分器

日期：2026-12-03
状态：DONE（可选依赖）

## 落地

- 评分边界独立在 `benchmark/graders/`，生产 API、worker、TaskRunner 不 import `deepeval`；单测用子进程断言 `aegisloop.execution` 未被加载。
- `benchmark/cases/semantic.json` 固定 20 个语义 case，`cases_checksum` 写入 manifest；`load_manifest` 校验数量和 checksum。
- `DeepEvalJudge` 是薄适配器：外部注入固定 metric，`provider/model/temperature` 固化；`deepeval` 未安装时抛 `JUDGE_UNAVAILABLE`，不是 0 分。
- `run_semantic_suite` 输出 `SCORED` / `JUDGE_UNSTABLE` / `GRADER_ERROR` 三态；`mean_score` 只覆盖 `SCORED`，错误与不稳定项单独计数，`note` 明示不按 0 分处理。
- 每 case 保存 system/user prompt、prompt sha256、原始响应、response sha256、token 与延迟字段。
- `samples>1` 时按 `unstable_threshold` 判定重复评分漂移，漂移项不进入均值。

## 验证

```bash
.venv/bin/python -m pytest tests/unit/test_deepeval_grader.py -q -o addopts=""
# 6 passed
```

覆盖：20 case 与 checksum 稳定；judge 异常 20/20 记 `JUDGE_CALL_FAILED` 且均值为 `None`；两次评分 0.2/0.9 被标 `JUDGE_UNSTABLE` 且不计入均值；prompt/response 哈希与 dataset checksum 可追溯；缺 `deepeval` 返回 `JUDGE_UNAVAILABLE`；评分器导入不加载 runtime。

## 边界

- 仓库未安装真实 `deepeval` 与 judge 凭据，CI 只跑 fake judge；真实 metric 需要 `pip install -e '.[grader]'` 并由 runner 注入固定 metric。
- 没有实验平台 UI、自动基线更新与多人标注一致性。
