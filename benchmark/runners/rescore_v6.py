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

from benchmark.cases.core import cases_for_version
from benchmark.graders.rubric_v6 import PILOT_IDS, RUBRICS, tier_score
from benchmark.runners.live_agent import extract_json_object, score_case

V5_MAIN = "docs/evidence/raw/matrix-live-core-v5.json"
V6_MEASURED = "docs/evidence/raw/core-v6/v6-measured-{case_id}.json"

# 本轮离线复核的两个试点题（另两个 constraint-scheduling / research-multistep
# 已在 v5 离线重打分中覆盖，见 rescore-core-v5-offline.json）。
V6_FINE_PILOTS = ("structured-report", "multi-hop-arithmetic")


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


# ---------------------------------------------------------------------------
# core-v6 批次：从已存 final_answer / tool_trace 离线重算细信号（零 live 调用）。
#
# 与 v5 路径的区别：v5 存档只有布尔向量、``fine`` 传 ``None``；v6 记录带完整
# 最终答案，可按 live 同一条谓词离线复算 ``fine``，再交 :func:`tier_score` 定档。
# 严格回放必须与存档 ``score`` / ``checks`` 逐条一致，否则中止（证明严格路径回归）。
# ---------------------------------------------------------------------------


def _calls_from_trace(tool_trace: list[dict[str, Any]]) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []
    for seq, entry in enumerate(tool_trace or [], start=1):
        calls.append(
            {
                "tool": entry["tool"],
                "arguments": entry.get("arguments") or {},
                "result": {"content": [{"json": entry.get("body") or {}}]},
                "seq": seq,
            }
        )
    return calls


def _fine_for(case_id: str, final_text: str) -> dict[str, Any]:
    """按 live 同一谓词从最终答案离线复算细信号。

    - ``structured-report``：``text_fields_ok`` = title / summary 均为非空字符串；
      不要求 ``status == complete``（那是 values_complete 检查项）。
    - ``multi-hop-arithmetic``：``sum_ok`` / ``difference_ok`` 把两个取值拆开，
      供审计"恰好算对一步"的可判定单元；档位映射本轮不变。
    """

    parsed = extract_json_object(final_text)  # 严格解析，不走宽松兜底
    fine: dict[str, Any] = {}
    if case_id == "structured-report":
        title_ok = (
            parsed is not None
            and isinstance(parsed.get("title"), str)
            and bool(parsed["title"].strip())
        )
        summary_ok = (
            parsed is not None
            and isinstance(parsed.get("summary"), str)
            and bool(parsed["summary"].strip())
        )
        fine["text_fields_ok"] = bool(title_ok and summary_ok)
    elif case_id == "multi-hop-arithmetic":
        int_ok = lambda v: isinstance(v, int) and not isinstance(v, bool)  # noqa: E731
        keys_ok = (
            parsed is not None
            and set(parsed) == {"sum", "difference"}
            and int_ok(parsed.get("sum"))
            and int_ok(parsed.get("difference"))
        )
        fine["sum_ok"] = bool(keys_ok and parsed.get("sum") == 40)
        fine["difference_ok"] = bool(keys_ok and parsed.get("difference") == 20)
    return fine


def _rescore_v6_pilot(case_id: str, records: list[dict[str, Any]]) -> dict[str, Any]:
    case_by_id = {case.id: case for case in cases_for_version("core-v6")}
    rows: list[dict[str, Any]] = []
    strict_vec: Counter[tuple[bool, ...]] = Counter()
    loose_vec: Counter[tuple[bool, ...]] = Counter()
    tier_dist: Counter[float] = Counter()
    old_scored: list[float] = []
    new_scored: list[float] = []

    for record in records:
        archived_score = record.get("score")
        archived_checks = list(record["signals"].get("checks", []))
        calls = _calls_from_trace(record.get("tool_trace") or [])
        final_text = record.get("final_answer") or ""

        strict_score, _strict_reason, strict_signals = score_case(
            case_by_id[case_id], calls, final_text, None, dataset_version="core-v5"
        )
        loose_score, _loose_reason, loose_signals = score_case(
            case_by_id[case_id], calls, final_text, None, dataset_version="core-v6"
        )
        strict_checks = list(strict_signals.get("checks", []))
        loose_checks = list(loose_signals.get("checks", []))

        if strict_checks != archived_checks or strict_score != archived_score:
            raise SystemExit(
                f"strict replay drifted in {case_id} "
                f"{record.get('run_id')}: archived={archived_score}/{archived_checks} "
                f"replayed={strict_score}/{strict_checks}"
            )

        fine = _fine_for(case_id, final_text)
        new_band, _tier_index = tier_score(case_id, strict_checks, fine)
        old_ratio = sum(bool(c) for c in strict_checks) / len(strict_checks)
        is_scored = (
            record.get("status") in {"COMPLETED", "INCOMPLETE"} and record.get("score") is not None
        )

        strict_vec[tuple(strict_checks)] += 1
        loose_vec[tuple(loose_checks)] += 1
        tier_dist[new_band] += 1
        if is_scored:
            old_scored.append(old_ratio)
            new_scored.append(new_band)

        rows.append(
            {
                "run_id": record.get("run_id"),
                "requested_model": record.get("requested_model"),
                "harness_version": record.get("harness_version"),
                "repeat_index": record.get("repeat_index"),
                "status": record.get("status"),
                "checks_strict": strict_checks,
                "checks_loose": loose_checks,
                "fine": fine,
                "old_ratio": round(old_ratio, 4),
                "new_band": new_band,
                "archived_tier": record["signals"].get("tier"),
                "changed": round(new_band - old_ratio, 4) != 0,
                "delta": round(new_band - old_ratio, 4),
            }
        )

    n = len(records)
    n_scored = len(old_scored)
    old_means = _means(old_scored, n)
    new_means = _means(new_scored, n)
    return {
        "case_id": case_id,
        "n": n,
        "n_scored": n_scored,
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
        "tier_distribution": {str(band): tier_dist[band] for band in sorted(tier_dist)},
        "middle_band_hit": {
            "0.75": tier_dist[0.75],
            "0.5": tier_dist[0.5],
            "0.25": tier_dist[0.25],
        },
        "strict_vectors": [
            {"checks": list(vec), "count": strict_vec[vec]}
            for vec in sorted(strict_vec, key=lambda v: strict_vec[v], reverse=True)
        ],
        "loose_vectors": [
            {"checks": list(vec), "count": loose_vec[vec]}
            for vec in sorted(loose_vec, key=lambda v: loose_vec[v], reverse=True)
        ],
        "rows": rows,
    }


def rescore_v6_pilots() -> dict[str, Any]:
    per_case: dict[str, Any] = {}
    for case_id in V6_FINE_PILOTS:
        records = json.loads(Path(V6_MEASURED.format(case_id=case_id)).read_text(encoding="utf-8"))[
            "results"
        ]
        per_case[case_id] = _rescore_v6_pilot(case_id, records)
    return {
        "schema_version": 1,
        "source_dataset": "core-v6",
        "note": (
            "v6 已存输出离线重打分，无新增 live 调用。旧分=通过检查项/检查项总数；"
            "新分=五档档位（fine 细信号从 final_answer 离线复算）。严格回放与存档 "
            "score/checks 逐条一致；宽松向量仅作格式兜底对照，不进主口径。"
        ),
        "conventions": {
            "scored_only": "分母为已评分记录（COMPLETED/INCOMPLETE 且 score 非空）",
            "conservative": "分母为全部计划运行；FAILED 强制计 0",
        },
        "per_case": per_case,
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
    parser = argparse.ArgumentParser(description="Offline v6 five-tier rescoring")
    parser.add_argument(
        "--dataset",
        choices=["v5", "v6"],
        default="v5",
        help="v5=离线重打 390 条 v5 存档；v6=从 v6 批次 final_answer 复算细信号",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("docs/evidence/raw/core-v6/rescore-core-v5-offline.json"),
    )
    args = parser.parse_args()

    if args.dataset == "v6":
        result = rescore_v6_pilots()
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        for case_id, entry in result["per_case"].items():
            print(
                f"{case_id}: n={entry['n']} scored={entry['n_scored']} "
                f"old={entry['old']} new={entry['new']} delta={entry['delta']} "
                f"tiers={entry['tier_distribution']}"
            )
        print(f"\nwrote {args.out}")
        return

    records = _load_v5_records()
    result = rescore(records)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(_markdown_table(result))
    print(f"\nwrote {args.out}")
    print(f"systematic_uplift={result['systematic_uplift']} upward={result['upward_cases']}")


if __name__ == "__main__":
    main()
