"""Merge core-v6 measured batches into the aggregate JSON and detail CSV.

Reads the six per-case measured batches under ``docs/evidence/raw/core-v6/``,
keeps their batch origin, and writes:

- ``matrix-live-core-v6.json`` — aggregate payload (v5 batches are never touched);
  each record also carries the offline loose rescore and its compliance flag.
- ``matrix-live-core-v6.csv`` — one row per run, including ``score_loose`` and
  the three-state ``format_compliance`` (true / false / N/A).
- ``v6-stats.json`` — per-case / per-config aggregates reused by the evidence docs.

The loose rescore and compliance classification are derived by
:mod:`benchmark.runners.v6_loose_rescore`; the strict replay inside it must
reproduce every archived score and check vector record-for-record.

Usage:
    PYTHONPATH=src:. .venv/bin/python -m benchmark.runners.build_v6_evidence
"""

from __future__ import annotations

import csv
import glob
import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from benchmark.runners.v6_loose_rescore import evaluate

RAW_DIR = Path("docs/evidence/raw/core-v6")
MEASURED_GLOB = "v6-measured-*.json"


def _is_scored(record: dict[str, Any]) -> bool:
    return record.get("status") in {"COMPLETED", "INCOMPLETE"} and record.get("score") is not None


def _load_batches() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    batches: list[dict[str, Any]] = []
    records: list[dict[str, Any]] = []
    for path in sorted(glob.glob(str(RAW_DIR / MEASURED_GLOB))):
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        batches.append({"file": Path(path).name, "run_count": len(payload["results"])})
        for record in payload["results"]:
            record["source_batch"] = Path(path).name
            records.append(record)
    return batches, records


def _identity(record: dict[str, Any]) -> tuple[str, str, str, int]:
    return (
        record["case_id"],
        record["requested_model"],
        record["harness_version"],
        record["repeat_index"],
    )


def _means(records: list[dict[str, Any]], score_key: str) -> dict[str, Any]:
    scored = [r[score_key] for r in records if _is_scored(r)]
    scored_mean = round(statistics.mean(scored), 4) if scored else None
    conservative = round(sum(scored) / len(records), 4) if records else None
    return {
        "n": len(records),
        "n_scored": len(scored),
        "mean_scored_only": scored_mean,
        "mean_conservative": conservative,
    }


def _compliance_by_case(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    by_case: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_case[row["case_id"]].append(row)
    out: dict[str, dict[str, Any]] = {}
    for case, rows_in in sorted(by_case.items()):
        contract = [r for r in rows_in if r["format_compliance"] != "N/A"]
        true = sum(1 for r in contract if r["format_compliance"] == "true")
        out[case] = {
            "denominator": len(contract),
            "compliant": true,
            "non_compliant": len(contract) - true,
            "rate": round(true / len(contract), 4) if contract else None,
        }
    return out


def build_stats(records: list[dict[str, Any]], overlay: dict[str, Any]) -> dict[str, Any]:
    by_case: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_config: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for record in records:
        by_case[record["case_id"]].append(record)
        by_config[(record["requested_model"], record["harness_version"])].append(record)

    case_stats = {
        case: {
            **_means(rs, "score"),
            "tiers": dict(Counter(r["score"] for r in rs)),
            "loose": _means(rs, "score_loose"),
        }
        for case, rs in sorted(by_case.items())
    }
    config_stats = {
        f"{model}|{harness}": {
            **_means(rs, "score"),
            "loose": _means(rs, "score_loose"),
        }
        for (model, harness), rs in sorted(by_config.items())
    }
    tokens = records[0].get("tokens") if records else None
    return {
        "run_count": len(records),
        "status": dict(Counter(r["status"] for r in records)),
        "failure_kind": dict(Counter(str(r.get("failure_kind")) for r in records)),
        "quota_blocked": dict(Counter(bool(r["quota_blocked"]) for r in records)),
        "tokens": {
            "total": sum(r["tokens"]["total"] for r in records if r.get("tokens")),
            "input": sum(r["tokens"]["input"] for r in records if r.get("tokens")),
            "output": sum(r["tokens"]["output"] for r in records if r.get("tokens")),
        },
        "case": case_stats,
        "config": config_stats,
        "compliance": overlay["compliance"],
        "compliance_by_case": _compliance_by_case(overlay["rows"]),
        "token_schema_sample": tokens,
    }


def write_csv(records: list[dict[str, Any]], path: Path) -> None:
    columns = [
        "case_id",
        "requested_model",
        "family",
        "harness_version",
        "repeat_index",
        "status",
        "score",
        "score_loose",
        "format_compliance",
        "tier",
        "rubric",
        "tokens_total",
        "tokens_input",
        "tokens_output",
        "failure_kind",
        "error_preview",
        "source_batch",
    ]
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        for record in records:
            tokens = record.get("tokens") or {}
            signals = record.get("signals") or {}
            writer.writerow(
                {
                    "case_id": record["case_id"],
                    "requested_model": record["requested_model"],
                    "family": record.get("family"),
                    "harness_version": record["harness_version"],
                    "repeat_index": record["repeat_index"],
                    "status": record["status"],
                    "score": record["score"],
                    "score_loose": record["score_loose"],
                    "format_compliance": record["format_compliance"],
                    "tier": signals.get("tier", ""),
                    "rubric": signals.get("rubric", "binary"),
                    "tokens_total": tokens.get("total"),
                    "tokens_input": tokens.get("input"),
                    "tokens_output": tokens.get("output"),
                    "failure_kind": record.get("failure_kind") or "",
                    "error_preview": (record.get("error_preview") or "").replace("\n", " "),
                    "source_batch": record.get("source_batch", ""),
                }
            )


def main() -> None:
    batches, records = _load_batches()
    overlay = evaluate(records)
    by_identity = {_identity(row): row for row in overlay["rows"]}

    enriched: list[dict[str, Any]] = []
    for record in records:
        row = by_identity[_identity(record)]
        record["score_loose"] = row["score_loose"]
        record["format_compliance"] = row["format_compliance"]
        enriched.append(record)

    stats = build_stats(enriched, overlay)

    aggregate = {
        "schema_version": 1,
        "dataset_version": "core-v6",
        "note": (
            "Incremental v6 grid only; v5 historical results are stored "
            "separately and never recomputed."
        ),
        "batches": batches,
        "run_count": len(enriched),
        "results": enriched,
    }
    (RAW_DIR / "matrix-live-core-v6.json").write_text(
        json.dumps(aggregate, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    write_csv(enriched, RAW_DIR / "matrix-live-core-v6.csv")
    (RAW_DIR / "v6-stats.json").write_text(
        json.dumps(stats, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"records={len(enriched)} batches={len(batches)}")
    print(f"tokens={stats['tokens']}")
    print(f"wrote {RAW_DIR / 'matrix-live-core-v6.json'}")
    print(f"wrote {RAW_DIR / 'matrix-live-core-v6.csv'}")


if __name__ == "__main__":
    main()
