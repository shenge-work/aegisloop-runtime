"""Recompute means, bootstrap CIs and cost tables from raw benchmark JSON.

One-click reproduction: point this at the raw result payloads (a single JSON file,
a directory of them, or several paths) and it rewrites the per-configuration table
without touching any stored metric. Live and calibration inputs must be passed as
separate ``--mode`` runs; the two populations are never aggregated together.

Examples:

    # Deterministic calibration table from the local raw payload
    PYTHONPATH=src:. python -m benchmark.runners.recompute \
        --input benchmark/results/dev-run.json --mode calibration \
        --output-json benchmark/reports/stats-calibration.json \
        --output-md benchmark/reports/stats-calibration.md

    # Live table once real runs exist under docs/evidence/raw
    PYTHONPATH=src:. python -m benchmark.runners.recompute \
        --input docs/evidence/raw --mode live \
        --output-json docs/evidence/raw/stats-live.json \
        --output-md docs/evidence/raw/stats-live.md
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from benchmark.runners.stats import (
    DEFAULT_BOOTSTRAP_RESAMPLES,
    DEFAULT_SEED,
    build_stats,
)


def _records_from_payload(payload: Any) -> tuple[list[dict[str, Any]], str | None]:
    # Only raw result payloads (`{"results": [...]}` or a bare record list) are
    # ingested. Plans, stats summaries and probe records are not score inputs.
    if isinstance(payload, dict):
        results = payload.get("results")
        if isinstance(results, list):
            return [row for row in results if isinstance(row, dict)], payload.get("dataset_version")
        return [], payload.get("dataset_version")
    if isinstance(payload, list):
        return [], None
    return [], None


def load_inputs(paths: list[Path]) -> tuple[list[dict[str, Any]], str | None]:
    records: list[dict[str, Any]] = []
    dataset_version: str | None = None
    for path in paths:
        if path.is_dir():
            files = sorted(p for p in path.rglob("*.json") if p.is_file())
        else:
            files = [path]
        for file in files:
            payload = json.loads(file.read_text(encoding="utf-8"))
            file_records, file_dataset = _records_from_payload(payload)
            records.extend(file_records)
            dataset_version = dataset_version or file_dataset
    return records, dataset_version


def _format_ci(row: dict[str, Any]) -> str:
    if row["ci_low"] is None or row["ci_high"] is None:
        return "n/a"
    return f"[{row['ci_low']:.4f}, {row['ci_high']:.4f}]"


def render_markdown(stats: dict[str, Any]) -> str:
    totals = stats["totals"]
    total_cost = f"${totals['cost_usd']}" if totals["cost_usd"] is not None else "n/a"
    lines = [
        f"# 评测统计表（{stats['mode']}）",
        "",
        f"- 数据集版本：`{stats.get('dataset_version') or '未标注'}`",
        f"- 重采样次数 B：{stats['bootstrap']['resamples']}；种子：{stats['bootstrap']['seed']}；"
        f"置信水平：{1 - stats['bootstrap']['alpha']:.0%}；方法：{stats['bootstrap']['method']}",
        f"- 合计：{totals['runs']} 次运行，{totals['scored']} 次已评分，"
        f"均值 {totals['mean_score']}，成本 {total_cost}",
        "",
        "| 家族 | 请求模型 | resolved 版本 | Harness | n | 成功 | 失败 | 已评分 | "
        "均值 | 95% CI | 成本 USD | token |",
        "| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: |",
    ]
    for row in stats["rows"]:
        lines.append(
            "| {family} | {requested} | {resolved} | {harness} | {n} | {success} | {failed} | "
            "{scored} | {mean} | {ci} | {cost} | {tokens} |".format(
                family=row["family"],
                requested=row["requested_model"],
                resolved=row["resolved_model_version"] or "—",
                harness=row["harness_version"],
                n=row["n"],
                success=row["success_tasks"],
                failed=row["failed"],
                scored=row["scored"],
                mean=row["mean_score"] if row["mean_score"] is not None else "n/a",
                ci=_format_ci(row),
                cost=f"${row['cost_usd']}" if row["cost_usd"] is not None else "n/a",
                tokens=row["tokens_total"] if row["tokens_total"] is not None else "n/a",
            )
        )
    lines.append("")
    lines.append(
        "说明：成本由运行记录里的 `cost_micros` 换算（USD = micros / 1,000,000），"
        "本表不套用自估单价；配额阻塞的运行不计入均值。live 与 calibration 必须分表复算。"
    )
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Recompute benchmark stats from raw JSON")
    parser.add_argument("--input", type=Path, action="append", required=True)
    parser.add_argument(
        "--mode",
        choices=("live", "calibration"),
        required=True,
        help="live = real model runs; calibration = FakeModel deterministic runs",
    )
    parser.add_argument("--output-json", type=Path)
    parser.add_argument("--output-md", type=Path)
    parser.add_argument("--resamples", type=int, default=DEFAULT_BOOTSTRAP_RESAMPLES)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    args = parser.parse_args()

    records, dataset_version = load_inputs(args.input)
    stats = build_stats(
        records,
        mode=args.mode,
        dataset_version=dataset_version,
        n_resamples=args.resamples,
        seed=args.seed,
    )
    stats["generated_at"] = datetime.now(UTC).isoformat()

    if args.output_json:
        args.output_json.parent.mkdir(parents=True, exist_ok=True)
        args.output_json.write_text(
            json.dumps(stats, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    if args.output_md:
        args.output_md.parent.mkdir(parents=True, exist_ok=True)
        args.output_md.write_text(render_markdown(stats), encoding="utf-8")

    summary = {
        "mode": args.mode,
        "runs": stats["totals"]["runs"],
        "rows": len(stats["rows"]),
    }
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
