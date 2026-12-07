"""Offline five-tier rescoring of the frozen core-v5 evidence.

The v5 main payload ``docs/evidence/raw/matrix-live-core-v5.json`` holds 390
records with complete boolean ``signals.checks`` vectors (length 2–6 per case).
The trimmed copy in the interview delivery package has no checks and must not be
used here.

Two mean conventions are kept separate and labeled everywhere:

- **仅已评分（scored-only）**: denominator is COMPLETED/INCOMPLETE records with a
  non-null score; this matches the published 0.7863 overall figure.
- **失败计 0（conservative）**: numerator is the scored-only sum, denominator is
  every planned run; FAILED records contribute 0 (their partial step scores are
  dropped). This matches the published 0.6855 conservative figure.

The old score is the pass ratio (passed checks / total checks); the new score is
the v6 five-tier band. No new live model calls are made.

Usage:
    PYTHONPATH=src:. .venv/bin/python -m benchmark.runners.rescore_v6 \
        --out docs/evidence/raw/core-v6/rescore-core-v5-offline.json
"""

from __future__ import annotations

import argparse
import json
import statistics
from collections import Counter
from pathlib import Path
from typing import Any

from benchmark.graders.rubric_v6 import PILOT_IDS, RUBRICS, tier_score

V5_MAIN = "docs/evidence/raw/matrix-live-core-v5.json"


def _load_v5_records() -> list[dict[str, Any]]:
    payload = json.loads(Path(V5_MAIN).read_text(encoding="utf-8"))
    return list(payload.get("results", []))


def _is_scored(record: dict[str, Any]) -> bool:
    return record.get("status") in {"COMPLETED", "INCOMPLETE"} and record.get("score") is not None


def _means(values: list[float], total: int) -> dict[str, float | None]:
    scored_mean = round(statistics.mean(values), 4) if values else None
    conservative = round(sum(values) / total, 4) if total else None
    return {"scored_only": scored_mean, "conservative": conservative}


def rescore(records: list[dict[str, Any]]) -> dict[str, Any]:
    per_case: dict[str, Any] = {}
    for case_id in PILOT_IDS:
        case_records = [r for r in records if r["case_id"] == case_id]
        scored = [r for r in case_records if _is_scored(r)]
        old_scored: list[float] = []
        new_scored: list[float] = []
        combo: Counter[tuple[bool, ...]] = Counter()
        combo_old: dict[tuple[bool, ...], float] = {}
        combo_new: dict[tuple[bool, ...], float] = {}
        for record in case_records:
            checks = list(record["signals"].get("checks", []))
            old = sum(checks) / len(checks) if checks else 0.0
            new, _ = tier_score(case_id, checks)
            if _is_scored(record):
                old_scored.append(old)
                new_scored.append(new)
            vec = tuple(checks)
            combo[vec] += 1
            combo_old[vec] = old
            combo_new[vec] = new
        old_means = _means(old_scored, len(case_records))
        new_means = _means(new_scored, len(case_records))
        per_case[case_id] = {
            "n": len(case_records),
            "n_scored": len(scored),
            "old": old_means,
            "new": new_means,
            "delta": {
                "scored_only": round(
                    (new_means["scored_only"] or 0) - (old_means["scored_only"] or 0), 4
                ),
                "conservative": round(
                    (new_means["conservative"] or 0) - (old_means["conservative"] or 0), 4
                ),
            },
            "rubric": RUBRICS[case_id],
            "vectors": [
                {
                    "checks": list(vec),
                    "count": combo[vec],
                    "old_score": combo_old[vec],
                    "new_score": combo_new[vec],
                    "delta": round(combo_new[vec] - combo_old[vec], 4),
                }
                for vec in sorted(combo, key=lambda v: combo[v], reverse=True)
            ],
        }
    upward_scored = [
        case_id for case_id, entry in per_case.items() if entry["delta"]["scored_only"] > 0
    ]
    return {
        "schema_version": 1,
        "source_dataset": "core-v5",
        "source_file": V5_MAIN,
        "target_rubric": "core-v6 five-tier",
        "conventions": {
            "scored_only": (
                "分母为已评分记录（COMPLETED/INCOMPLETE 且 score 非空），与对外 0.7863 同口径"
            ),
            "conservative": "分母为全部计划运行；FAILED 强制计 0，不计部分步骤分，与 0.6855 同口径",
        },
        "note": (
            "同一批 v5 已存输出离线重打分，无新增 live 调用。"
            "旧分=通过检查项/检查项总数；新分=五档档位。"
        ),
        "per_case": per_case,
        "systematic_uplift": bool(upward_scored),
        "upward_cases": upward_scored,
    }


def _markdown_table(result: dict[str, Any]) -> str:
    lines = [
        "| case | n | 已评分 n | 旧均值·已评分 | 新均值·已评分 | Δ·已评分 | "
        "旧均值·失败计0 | 新均值·失败计0 | Δ·失败计0 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for case_id, entry in result["per_case"].items():
        lines.append(
            f"| {case_id} | {entry['n']} | {entry['n_scored']} | "
            f"{entry['old']['scored_only']:.4f} | {entry['new']['scored_only']:.4f} | "
            f"{entry['delta']['scored_only']:+.4f} | "
            f"{entry['old']['conservative']:.4f} | {entry['new']['conservative']:.4f} | "
            f"{entry['delta']['conservative']:+.4f} |"
        )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Offline v6 five-tier rescoring of v5 evidence")
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("docs/evidence/raw/core-v6/rescore-core-v5-offline.json"),
    )
    args = parser.parse_args()

    records = _load_v5_records()
    result = rescore(records)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(_markdown_table(result))
    print(f"\nwrote {args.out}")
    print(f"systematic_uplift={result['systematic_uplift']} upward={result['upward_cases']}")


if __name__ == "__main__":
    main()
