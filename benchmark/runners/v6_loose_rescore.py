"""Offline strict / loose rescore and format-compliance overlay for core-v6.

The frozen v6 measured batches carry the complete ``final_answer`` and
``tool_trace``, so every run can be re-scored offline; this module makes **zero**
live model calls.

Two scoring conventions are kept side by side:

- **strict** — the archived score, reproduced by replaying the v5 strict JSON
  path (``dataset_version="core-v5"``). Replay must match the archived score and
  check vector record-for-record; any mismatch aborts the overlay and proves the
  strict path regressed.
- **loose** — the v6 grid path: strict JSON first, then an ``ast.literal_eval``
  fallback that accepts only a pure-literal dict. Fact / value and process
  predicates are unchanged; the fallback touches the JSON parseability check only.

``format_compliance`` is independent of the ability score:

- ``true`` / ``false`` only for cases whose rubric has a JSON parseability check
  (detected from the rubric check labels, not a hard-coded case list);
- ``"N/A"`` for narrative / tool-trace cases, which are excluded from the
  compliance denominator instead of being counted as non-compliant.

Usage:
    PYTHONPATH=src:. .venv/bin/python -m benchmark.runners.v6_loose_rescore
"""

from __future__ import annotations

import glob
import json
import statistics
from pathlib import Path
from typing import Any

from benchmark.cases.core import cases_for_version
from benchmark.graders.rubric_v6 import RUBRICS, check_kinds, has_json_contract
from benchmark.runners.live_agent import extract_json_object, score_case

RAW_DIR = Path("docs/evidence/raw/core-v6")
MEASURED_GLOB = "v6-measured-*.json"
EXCLUDED_CASE = "conflicting-evidence-v2"


def _is_scored(record: dict[str, Any]) -> bool:
    return record.get("status") in {"COMPLETED", "INCOMPLETE"} and record.get("score") is not None


def _calls_from_trace(tool_trace: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Rebuild the call envelope ``score_case`` expects from the archived trace."""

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


def _replay(record: dict[str, Any], *, dataset_version: str) -> tuple[float | None, list[bool]]:
    case = _CASE_BY_ID[record["case_id"]]
    score, _reason, signals = score_case(
        case,
        _calls_from_trace(record.get("tool_trace") or []),
        record.get("final_answer") or "",
        None,
        memory_recalled=bool(record["signals"].get("memory_recalled")),
        skill_selections=[],
        approvals=[],
        memory_written=bool(record["signals"].get("memory_written")),
        memory_supersedes=list(record.get("memory_supersedes") or []),
        dataset_version=dataset_version,
    )
    return score, list(signals.get("checks", []))


def _compliance(record: dict[str, Any]) -> str:
    """Three-state compliance: true / false / N/A."""

    if not _is_scored(record):
        return "N/A"
    if not has_json_contract(record["case_id"]):
        return "N/A"
    return "true" if extract_json_object(record.get("final_answer") or "") is not None else "false"


def _mean(values: list[float], planned: int) -> dict[str, float | None]:
    scored_only = round(statistics.mean(values), 4) if values else None
    conservative = round(sum(values) / planned, 4) if planned else None
    return {"scored_only": scored_only, "conservative": conservative}


def _group_means(records: list[dict[str, Any]], key: str) -> dict[str, dict[str, Any]]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for record in records:
        groups.setdefault(record[key], []).append(record)
    out: dict[str, dict[str, Any]] = {}
    for group, rows in sorted(groups.items()):
        strict = [r["score"] for r in rows if _is_scored(r)]
        loose = [r["score_loose"] for r in rows if _is_scored(r)]
        out[group] = {
            "n": len(rows),
            "n_scored": len(strict),
            "strict": _mean(strict, len(rows)),
            "loose": _mean(loose, len(rows)),
        }
    return out


def _compliance_stats(records: list[dict[str, Any]]) -> dict[str, Any]:
    contract = [r for r in records if has_json_contract(r["case_id"]) and _is_scored(r)]
    true = sum(1 for r in contract if r["format_compliance"] == "true")
    false = sum(1 for r in contract if r["format_compliance"] == "false")
    na = [r for r in records if r["format_compliance"] == "N/A"]
    grid_true = sum(1 for r in records if r["format_compliance"] == "true")
    grid_false = sum(1 for r in records if r["format_compliance"] == "false")
    return {
        "contract": {
            "compliant": true,
            "non_compliant": false,
            "denominator_scored": len(contract),
            "rate": round(true / len(contract), 4) if contract else None,
        },
        "grid_reference": {
            "compliant": grid_true,
            "non_compliant": grid_false,
            "na": len(na),
            "scored_total": sum(1 for r in records if _is_scored(r)),
            "planned_total": len(records),
            "note": "叙述类 / 工具轨迹题记 N/A；本参考值不能当作模型格式能力指标。",
        },
    }


def evaluate(records: list[dict[str, Any]]) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    strict_mismatches: list[dict[str, Any]] = []
    flips: list[dict[str, Any]] = []

    for record in records:
        archived_score = record.get("score")
        archived_checks = list(record["signals"].get("checks", []))

        strict_score, strict_checks = _replay(record, dataset_version="core-v5")
        loose_score, loose_checks = _replay(record, dataset_version="core-v6")

        if strict_score != archived_score or strict_checks != archived_checks:
            strict_mismatches.append(
                {
                    "case_id": record["case_id"],
                    "requested_model": record["requested_model"],
                    "harness_version": record["harness_version"],
                    "repeat_index": record["repeat_index"],
                    "archived_score": archived_score,
                    "replayed_strict_score": strict_score,
                    "archived_checks": archived_checks,
                    "replayed_strict_checks": strict_checks,
                }
            )

        labels = RUBRICS.get(record["case_id"], {}).get("check_labels", ())
        kinds = check_kinds(record["case_id"])
        check_flips: list[dict[str, Any]] = []
        for index, (old, new) in enumerate(zip(archived_checks, loose_checks, strict=False)):
            if old != new:
                check_flips.append(
                    {
                        "index": index,
                        "label": labels[index] if index < len(labels) else f"check_{index}",
                        "kind": kinds[index] if index < len(kinds) else "unknown",
                        "strict": bool(old),
                        "loose": bool(new),
                    }
                )
        row = {
            "_config": f"{record['requested_model']}|{record['harness_version']}",
            "case_id": record["case_id"],
            "requested_model": record["requested_model"],
            "harness_version": record["harness_version"],
            "repeat_index": record["repeat_index"],
            "status": record["status"],
            "score": archived_score,
            "score_loose": loose_score,
            "checks_strict": archived_checks,
            "checks_loose": loose_checks,
            "format_compliance": _compliance(record),
            "check_flips": check_flips,
        }
        rows.append(row)

        if archived_score != loose_score or check_flips:
            flipped_kinds = {item["kind"] for item in check_flips}
            flips.append(
                {
                    "case_id": record["case_id"],
                    "requested_model": record["requested_model"],
                    "harness_version": record["harness_version"],
                    "repeat_index": record["repeat_index"],
                    "strict_score": archived_score,
                    "loose_score": loose_score,
                    "check_flips": check_flips,
                    "flipped_kinds": sorted(flipped_kinds),
                }
            )

    if strict_mismatches:
        raise SystemExit(
            f"strict replay drifted from archived v6 records: "
            f"{len(strict_mismatches)} mismatch(es); "
            "the v5 strict path must reproduce archived scores/checks exactly."
        )

    scored = [r for r in rows if _is_scored(r)]
    strict_overall = _mean([r["score"] for r in scored], len(rows))
    loose_overall = _mean([r["score_loose"] for r in scored], len(rows))

    kept = [r for r in rows if r["case_id"] != EXCLUDED_CASE]
    kept_scored = [r for r in kept if _is_scored(r)]
    strict_kept = _mean([r["score"] for r in kept_scored], len(kept))
    loose_kept = _mean([r["score_loose"] for r in kept_scored], len(kept))

    non_format_flips = [
        flip for flip in flips if any(item["kind"] != "format" for item in flip["check_flips"])
    ]

    return {
        "schema_version": 1,
        "source_dataset": "core-v6",
        "note": (
            "离线重打分，无 live 调用。strict=存档严格 JSON 口径；loose=v6 宽松字面量兜底；"
            "format_compliance 与能力分分离，JSON 契约题之外记 N/A。"
        ),
        "overall": {
            "strict": strict_overall,
            "loose": loose_overall,
            "excluding_conflicting_evidence_v2": {"strict": strict_kept, "loose": loose_kept},
        },
        "compliance": _compliance_stats(rows),
        "by_case": _group_means(rows, "case_id"),
        "by_config": _group_means(rows, "_config"),
        "flips": flips,
        "flip_count": len(flips),
        "non_format_flip_records": non_format_flips,
        "rows": rows,
    }


def load_records() -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for path in sorted(glob.glob(str(RAW_DIR / MEASURED_GLOB))):
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        records.extend(payload["results"])
    return records


_CASE_BY_ID = {case.id: case for case in cases_for_version("core-v6")}


def main() -> None:
    records = load_records()
    result = evaluate(records)
    out = RAW_DIR / "v6-loose-rescore.json"
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"records={len(records)} flipped={result['flip_count']}")
    print(f"strict={result['overall']['strict']} loose={result['overall']['loose']}")
    print(f"compliance={result['compliance']['contract']}")
    if result["non_format_flip_records"]:
        print(
            "WARNING: non-format check flips present: "
            f"{len(result['non_format_flip_records'])} record(s)"
        )
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
