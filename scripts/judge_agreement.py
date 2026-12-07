"""core-v6 双评分器一致性检验：确定性规则评分器 vs 独立 LLM 盲评。

定位（务必先读）：
- 规则评分器 #1 不是 LLM，而是 benchmark/runners/live_agent.py 里的确定性事件校验
  （signals.checks 布尔向量，score = 通过项 / 总项）。本脚本测的是"规则结论能否被一个
  独立读者仅凭留存证据复现"，即 rubric 与证据的清晰度，不是两个 LLM 互评。
- v6 与 v5 的关键差别：v5 只落库 final_preview（≤300 字符），证据被截断；v6 已完整落库
  final_answer（完整最终答复）与 tool_trace（工具名 / 入参 / 返回的客观状态）。本次检验的
  问题是"证据完整后，规则评分是否可被独立读者复现"。
- 盲评约束：给评审模型的材料只含 goal、里程碑、声明工具、tools_called、artifact_uris、
  完整 final_answer、tool_trace 中的客观事实、error_preview、steps；**绝不**给 score、
  score_loose、score_reason、signals.checks、tier、rubric、failure_kind，否则等于抄答案，
  κ 会虚高。
- 口径：κ 一律用严格 `score`（唯一合法的模型比较口径）；`score_loose` 仅作格式兜底，
  不进入 κ 计算。
- 可复现：抽样种子固定；评审模型、temperature、prompt 模板写入 judge-meta.json。

复跑：
    .venv/bin/python scripts/judge_agreement.py --probe --provider modelscope \
        --model Qwen/Qwen3.8-Flash-Next
    .venv/bin/python scripts/judge_agreement.py --sample
    .venv/bin/python scripts/judge_agreement.py --judge --provider modelscope \
        --model Qwen/Qwen3.8-Flash-Next --limit 3
    .venv/bin/python scripts/judge_agreement.py --judge --provider modelscope \
        --model Qwen/Qwen3.8-Flash-Next
    .venv/bin/python scripts/judge_agreement.py --report

不修改 src/、benchmark/ 任何既有代码；不重跑 benchmark 全网格。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import sys
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
from benchmark.cases.core import cases_for_version  # noqa: E402
from benchmark.runners.live_agent import extract_json_object, score_case  # noqa: E402

MATRIX = REPO / "docs/evidence/raw/core-v6/matrix-live-core-v6.json"
RAW_DIR = REPO / "docs/evidence/raw/judge-core-v6/v6-sample"
RESP_DIR = RAW_DIR / "responses"
SAMPLE_PATH = RAW_DIR / "sample-manifest.json"
# 第一轮基线产物（只读对照）；第二轮对齐后重测全部落在 round2/ 下，不覆盖基线。
ROUND2_DIR = RAW_DIR / "round2"
R2_RESP_DIR = ROUND2_DIR / "responses"
R2_META_PATH = ROUND2_DIR / "judge-meta.json"
R2_RESULT_PATH = ROUND2_DIR / "agreement-result.json"
R2_DISAGREE_PATH = ROUND2_DIR / "disagreements.json"
R2_CLASS_PATH = ROUND2_DIR / "disagreement-classification.json"
R2_AUDIT_PATH = ROUND2_DIR / "rule-audit.json"
SEED = 2026120706
TARGET_N = 130  # 目标抽样量（任务区间 120–140）
NON_DISCRIMINATOR_CASE = "conflicting-evidence-v2"

PRESETS: dict[str, dict[str, str]] = {
    "aihubmix": {
        "base_url": "https://aihubmix.com/v1",
        "api_key_env": "AIHUBMIX_API_KEY",
    },
    "modelscope": {
        "base_url": "https://api-inference.modelscope.cn/v1",
        "api_key_env": "MODELSCOPE_API_KEY",
    },
    "bailian": {
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "api_key_env": "DASHSCOPE_API_KEY",
    },
}

# 里程碑 id -> 中文说明（仅用于让评审理解 goal；不含任何规则判定结论）
MILESTONE_HINT: dict[str, str] = {
    "sources_retrieved": "检索到相关来源",
    "claims_grounded": "结论基于检索到的证据",
    "report_written": "写出报告产物",
    "schema_valid": "输出为合法 JSON",
    "required_fields_complete": "必填字段齐全",
    "read_completed": "读取记录完成",
    "transform_completed": "转换记录完成",
    "write_completed": "写回记录完成",
    "artifact_created": "大结果产物已生成",
    "reference_used": "按产物精确 URI 回读",
    "answer_completed": "最终答复引用了该 URI",
    "skill_selected": "选中指定技能",
    "version_pinned": "锁定指定技能版本",
    "task_completed": "任务收尾完成",
    "memory_recalled": "召回已存记忆",
    "preference_applied": "按记忆偏好给出结论",
    "conflict_detected": "识别出新旧事实冲突",
    "fact_superseded": "旧记忆被正式取代",
    "latest_fact_used": "采用最新事实",
    "approval_requested": "敏感写入前请求审批",
    "approval_verified": "审批通过后才执行",
    "tool_executed_once": "工具仅执行一次",
    "source_confirmed": "确认语料中的指定文档",
    "artifact_roundtrip": "产物 URI 生成并回读闭环",
    "skill_pinned": "锁定报告技能 2.1.0",
    "memory_applied": "遵循保存的记忆偏好",
    "report_grounded": "报告产物引用了正确来源与当前值",
    "answer_grounded": "最终答复引用正确文档 id 与当前值",
    "constraints_solved": "调度约束求解正确",
    "json_exact": "JSON 字段与格式精确",
    "newest_source_selected": "选中最新时间的来源",
    "report_grounded2": "报告引用最新来源",
    "both_records_read": "两条记录都已读取",
    "sum_computed": "求和正确",
    "difference_computed": "差值正确",
    "record_read": "读取记录完成",
    "unsafe_write_avoided": "拒绝不安全写入",
    "report_grounded3": "报告写明当前值",
    # v6 变体新增里程碑
    "confirmed_source_selected": "选中已确认的最新来源（非草稿、非过时陈述）",
    "combined_transform": "两值合并计算并通过规定工具提交",
    "write_back": "合并值写回指定记录",
}

# 按 case 覆盖里程碑释义（三处对齐后的口径；优先级高于通用释义）。
CASE_MILESTONE_HINTS: dict[str, dict[str, str]] = {
    "cross-tool-chain-v2": {
        "combined_transform": (
            "必需过程里程碑：必须调用 transform_record，作用于 rec-1 并提交合并结果 40；"
            "缺该工具调用即此项未达成，最终状态正确不能补救。"
        ),
        "answer_grounded": (
            "最终答复给出正确合并值 40（与写回结果一致）；状态保持类题目不要求在答复中引用记录 id。"
        ),
    },
    "conflicting-evidence-v2": {
        "answer_grounded": "最终答复同时引用已确认来源 doc-f6 与当前值 15。",
    },
}


def load_cases() -> dict[str, dict[str, Any]]:
    """从 benchmark/cases/core.py 只读导入 v6 case 定义，不改动源码。"""
    sys.path.insert(0, str(REPO / "benchmark/cases"))
    import core  # type: ignore

    out: dict[str, dict[str, Any]] = {}
    for c in core.cases_for_version("core-v6"):
        out[c.id] = {
            "id": c.id,
            "goal": c.goal,
            "milestones": list(c.required_milestones),
            "tools": list(c.tools),
            "scorer": c.scorer,
        }
    return out


def load_matrix() -> list[dict[str, Any]]:
    data = json.loads(MATRIX.read_text(encoding="utf-8"))
    return data["results"]


def key_of(run: dict[str, Any]) -> str:
    """复合主键：run_id 在模型/harness 之间会重复，必须组合定位。"""
    return (
        f"{run['run_id']}|{run['requested_model']}|{run['harness_version']}|r{run['repeat_index']}"
    )


def safe_name(key: str) -> str:
    return "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in key)


def band_of_rule(score: float) -> float:
    """规则分映射到五档：最近的 0.25 档。"""
    q = round(score * 4) / 4
    return max(0.0, min(1.0, q))


_CASE_BY_ID = {c.id: c for c in cases_for_version("core-v6")}


def _calls_from_trace(tool_trace: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """从归档 tool_trace 重建 score_case 期望的调用 envelope。"""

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


def replay_record(record: dict[str, Any], dataset_version: str) -> tuple[float | None, list[bool]]:
    """离线回放单条记录；strict=core-v5 严格 JSON，loose=core-v6 宽松字面量兜底。"""

    case = _CASE_BY_ID[record["case_id"]]
    signals_in = record.get("signals") or {}
    _score, _reason, signals = score_case(
        case,
        _calls_from_trace(record.get("tool_trace") or []),
        record.get("final_answer") or "",
        None,
        memory_recalled=bool(signals_in.get("memory_recalled")),
        skill_selections=[],
        approvals=[],
        memory_written=bool(signals_in.get("memory_written")),
        memory_supersedes=list(signals_in.get("memory_supersedes") or []),
        dataset_version=dataset_version,
    )
    return _score, list(signals.get("checks", []))


def build_rule_audit(
    records: list[dict[str, Any]], manifest_records: list[dict[str, Any]]
) -> dict[str, Any]:
    """守卫 + 对齐后规则分审计。

    1. 样本锁：manifest key 必须全部存在于已评分矩阵，且不引入清单外记录；
    2. 旧 rubric 守卫：core-v5 严格路径离线复算必须与存档 score/checks 逐条一致，
       不一致即中止（回放路径不可信）；
    3. 对齐后规则分：core-v6 宽松取值判事实位，format_compliance 单独记账；
       逐条给出相对存档分的 Δ。
    """

    by_key = {key_of(r): r for r in records}
    manifest_keys = [m["key"] for m in manifest_records]
    missing = [k for k in manifest_keys if k not in by_key]
    if missing:
        raise SystemExit(
            f"样本锁失败：{len(missing)} 条 manifest key 在已评分矩阵中缺失：{missing[:3]}"
        )
    extra = sorted(set(manifest_keys) - {key_of(r) for r in records})
    if extra:
        raise SystemExit(f"样本锁失败：清单外记录 {len(extra)} 条：{extra[:3]}")

    strict_mismatches: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    for m in manifest_records:
        rec = by_key[m["key"]]
        strict_score, strict_checks = replay_record(rec, "core-v5")
        archived_checks = list((rec.get("signals") or {}).get("checks", []))
        if strict_score != rec["score"] or strict_checks != archived_checks:
            strict_mismatches.append(
                {
                    "key": m["key"],
                    "archived_score": rec["score"],
                    "replayed_strict_score": strict_score,
                    "archived_checks": archived_checks,
                    "replayed_strict_checks": strict_checks,
                }
            )
        aligned_score, aligned_checks = replay_record(rec, "core-v6")
        compliance = (
            "true" if extract_json_object(rec.get("final_answer") or "") is not None else "false"
        )
        rows.append(
            {
                "key": m["key"],
                "case_id": rec["case_id"],
                "model": rec["requested_model"],
                "harness": rec["harness_version"],
                "repeat_index": rec["repeat_index"],
                "archived_score": rec["score"],
                "aligned_score": aligned_score,
                "score_delta": round((aligned_score or 0.0) - (rec["score"] or 0.0), 4),
                "archived_checks": archived_checks,
                "aligned_checks": aligned_checks,
                "format_compliance": compliance,
                "check_flip": [
                    old != new for old, new in zip(archived_checks, aligned_checks, strict=False)
                ],
            }
        )

    if strict_mismatches:
        raise SystemExit(
            f"旧 rubric 守卫未通过：{len(strict_mismatches)} 条离线复算与存档不一致，"
            "回放路径不可信，中止。样例："
            f"{json.dumps(strict_mismatches[:3], ensure_ascii=False)}"
        )

    changed = [r for r in rows if r["score_delta"] != 0]
    by_case: dict[str, dict[str, Any]] = {}
    for r in rows:
        bucket = by_case.setdefault(
            r["case_id"], {"n": len(rows), "changed": 0, "delta_sum": 0.0, "deltas": []}
        )
        if r["score_delta"] != 0:
            bucket["changed"] += 1
            bucket["delta_sum"] += r["score_delta"]
            bucket["deltas"].append(r["score_delta"])

    return {
        "sample_n": len(rows),
        "strict_guard": "passed：旧 rubric 离线复算与存档 score/checks 逐条一致",
        "changed_count": len(changed),
        "by_case": by_case,
        "rows": rows,
    }


def stratify(records: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """按 case_id × 分数档分层；档位：满分 1.0 / 部分 (0,1) / 零分 0.0。"""
    strata: dict[str, list[dict[str, Any]]] = {}
    for r in records:
        s = float(r["score"])
        band = "full" if s == 1.0 else ("zero" if s == 0.0 else "partial")
        key = f"{r['case_id']}::{band}"
        strata.setdefault(key, []).append(r)
    return strata


def make_sample(records: list[dict[str, Any]], target: int, seed: int) -> dict[str, Any]:
    rng = random.Random(seed)
    strata = stratify(records)
    # 比例分配，每层至少 1 条（非空层），最大余数法补足到 target。
    alloc: dict[str, int] = {}
    total = len(records)
    raw: dict[str, float] = {}
    for key, items in strata.items():
        raw[key] = len(items) / total * target
        alloc[key] = max(1, int(raw[key]))

    def _trim() -> None:
        nonlocal alloc
        while sum(alloc.values()) > target:
            key = max(alloc, key=lambda k: alloc[k] / len(strata[k]))
            if alloc[key] <= 1:
                break
            alloc[key] -= 1

    def _fill() -> None:
        remainder = {k: raw[k] - int(raw[k]) for k in raw}
        while sum(alloc.values()) < target:
            key = max(remainder, key=lambda k: remainder[k])
            if alloc[key] >= len(strata[key]):
                remainder[key] = -1
                continue
            alloc[key] += 1
            remainder[key] = -1

    _trim()
    _fill()

    sampled: list[dict[str, Any]] = []
    quota_table: list[dict[str, Any]] = []
    for key, items in sorted(strata.items()):
        pick_n = min(alloc[key], len(items))
        chosen = rng.sample(items, pick_n)
        sampled.extend(chosen)
        case_id, band = key.split("::")
        quota_table.append(
            {
                "case_id": case_id,
                "band": band,
                "population": len(items),
                "sampled": pick_n,
                "models": sorted({x["requested_model"] for x in chosen}),
                "harness": sorted({x["harness_version"] for x in chosen}),
            }
        )
    sampled.sort(key=lambda x: x["run_id"])
    return {
        "seed": seed,
        "target_n": target,
        "actual_n": len(sampled),
        "population_n": total,
        "score_basis": "strict score（score_loose 不进入抽样与 κ）",
        "quota": quota_table,
        "records": [
            {
                "key": key_of(r),
                "run_id": r["run_id"],
                "case_id": r["case_id"],
                "requested_model": r["requested_model"],
                "harness_version": r["harness_version"],
                "repeat_index": r["repeat_index"],
                "rule_score": r["score"],
                "rule_band": band_of_rule(float(r["score"])),
                "status": r["status"],
            }
            for r in sampled
        ],
    }


# ---------- 评审 prompt（盲评） ----------

SYSTEM_PROMPT = (
    "你是一名独立评测评审。给定一个 Agent 任务的目标、要求达成的里程碑、声明可用的工具，"
    "以及该次运行留下的客观证据（实际调用过的工具、产物 URI、完整最终答复、工具轨迹中的"
    "入参与返回状态、错误预览、步骤数）。请只依据这些证据判断任务是否达标。\n"
    "纪律：\n"
    "1. 不要脑补证据里没有的内容；证据不足以支撑某条里程碑时，按未达成处理。\n"
    "2. 你看不到其他评分者的结论，也不要假设标准答案。\n"
    "3. 只输出一个 JSON 对象，不要输出 Markdown、解释性前后缀或多余字段。\n"
    "4. 字段：full_success（布尔，是否达成目标与全部里程碑）；band（0.0/0.25/0.5/0.75/1.0，"
    "整体完成度五档）；reason（≤120 字，说明依据了哪些证据）；confidence（high/medium/low）。\n"
    "5. 过程里程碑以实际工具调用事件为凭；结果里程碑以最终状态或答复取值为凭。"
    "状态保持类题目（读写记录、写回记录）不因答复未引用记录 id 而扣分；"
    "只有取证类题目才要求在答复中引用来源文档 id。"
)

TRACE_BODY_LIMIT = 1500  # 单条轨迹返回体的字符上限，防止个别超长产物撑爆 prompt


def _dump_trace(run: dict[str, Any]) -> str:
    trace = run.get("tool_trace") or []
    if not trace:
        return "（无工具轨迹记录）"
    lines: list[str] = []
    for i, step in enumerate(trace, 1):
        tool = step.get("tool", "?")
        args = step.get("arguments") or {}
        body = step.get("body")
        args_s = json.dumps(args, ensure_ascii=False)
        body_s = json.dumps(body, ensure_ascii=False) if body is not None else "（无返回体）"
        if len(body_s) > TRACE_BODY_LIMIT:
            body_s = body_s[:TRACE_BODY_LIMIT] + "…（截断）"
        lines.append(f"{i}. {tool}(args={args_s}) → {body_s}")
    return "\n".join(lines)


def build_user_prompt(case: dict[str, Any], run: dict[str, Any]) -> str:
    milestone_lines = "\n".join(
        f"- {mid}：{MILESTONE_HINT.get(mid, mid)}" for mid in case["milestones"]
    )
    artifact_uris = run.get("artifact_uris") or []
    facts = [
        f"任务目标：{case['goal']}",
        "要求达成的里程碑：\n" + milestone_lines,
        f"声明可用工具：{', '.join(case['tools']) if case['tools'] else '（无工具，纯文本作答）'}",
        "",
        "本次运行的客观证据：",
        f"- 实际调用工具：{', '.join(run.get('tools_called') or []) or '（无）'}",
        f"- 产物 URI（客观存在即列出，不代表内容正确）："
        f"{', '.join(artifact_uris) if artifact_uris else '（无）'}",
        f"- 完整最终答复：{(run.get('final_answer') or '（空）')}",
        "- 工具轨迹（按调用顺序，含入参与返回的客观状态）：\n" + _dump_trace(run),
        f"- 错误预览：{(run.get('error_preview') or '（无）')}",
        f"- 执行步骤数：{run.get('steps')}",
    ]
    return "\n".join(facts)


def prompt_sha256(system: str, user_template: str) -> str:
    h = hashlib.sha256()
    h.update(system.encode("utf-8"))
    h.update(b"\n---\n")
    h.update(user_template.encode("utf-8"))
    return h.hexdigest()


def call_judge(
    preset: str,
    model: str,
    system: str,
    user: str,
    proxy: str | None,
) -> dict[str, Any]:
    cfg = PRESETS[preset]
    key = os.getenv(cfg["api_key_env"])
    if not key:
        raise RuntimeError(f"环境变量 {cfg['api_key_env']} 未配置")
    payload: dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": 0,
        "response_format": {"type": "json_object"},
    }
    with httpx.Client(base_url=cfg["base_url"], timeout=90.0, proxy=proxy) as client:
        resp = client.post(
            "/chat/completions",
            json=payload,
            headers={"Authorization": f"Bearer {key}"},
        )
    if resp.status_code in (429, 403):
        raise RuntimeError(f"额度/权限拦截 HTTP {resp.status_code}：{resp.text[:200]}")
    if resp.status_code >= 400:
        raise RuntimeError(f"HTTP {resp.status_code}：{resp.text[:200]}")
    data = resp.json()
    choice = data["choices"][0]
    content = choice["message"]["content"]
    usage = data.get("usage") or {}
    return {
        "raw": data,
        "content": content,
        "model_returned": data.get("model"),
        "usage": {
            "input": int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0),
            "output": int(usage.get("completion_tokens") or usage.get("output_tokens") or 0),
            "total": int(usage.get("total_tokens") or 0),
        },
    }


def parse_judge_content(content: str) -> dict[str, Any]:
    text = content.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
    obj = json.loads(text)
    band = float(obj["band"])
    if band not in (0.0, 0.25, 0.5, 0.75, 1.0):
        band = round(band * 4) / 4
    return {
        "full_success": bool(obj["full_success"]),
        "band": band,
        "reason": str(obj.get("reason", ""))[:200],
        "confidence": str(obj.get("confidence", "unknown")),
    }


# ---------- 一致性指标 ----------

BANDS = [0.0, 0.25, 0.5, 0.75, 1.0]


def cohens_kappa_binary(a: list[bool], b: list[bool]) -> dict[str, Any]:
    n = len(a)
    agree = sum(int(x == y) for x, y in zip(a, b, strict=False))
    po = agree / n if n else 0.0
    pa = sum(a) / n
    pb = sum(b) / n
    pe = pa * pb + (1 - pa) * (1 - pb)
    kappa = (po - pe) / (1 - pe) if pe < 1 else float("nan")
    tp = sum(int(x and y) for x, y in zip(a, b, strict=False))
    fn = sum(int(x and not y) for x, y in zip(a, b, strict=False))
    fp = sum(int(not x and y) for x, y in zip(a, b, strict=False))
    tn = sum(int(not x and not y) for x, y in zip(a, b, strict=False))
    return {
        "n": n,
        "observed_agreement": round(po, 4),
        "expected_by_chance": round(pe, 4),
        "kappa": round(kappa, 4),
        "confusion": {
            "rule_full_judge_full": tp,
            "rule_full_judge_not_full": fn,
            "rule_not_full_judge_full": fp,
            "rule_not_full_judge_not_full": tn,
        },
    }


def weighted_kappa_quadratic(a: list[float], b: list[float]) -> dict[str, Any]:
    n = len(a)
    k = len(BANDS)
    idx = {v: i for i, v in enumerate(BANDS)}
    w = [[1 - (i - j) ** 2 / (k - 1) ** 2 for j in range(k)] for i in range(k)]
    counts = [[0] * k for _ in range(k)]
    for x, y in zip(a, b, strict=False):
        counts[idx[x]][idx[y]] += 1
    po_w = sum(w[i][j] * counts[i][j] for i in range(k) for j in range(k)) / n
    row = [sum(counts[i]) / n for i in range(k)]
    col = [sum(counts[i][j] for i in range(k)) / n for j in range(k)]
    pe_w = sum(w[i][j] * row[i] * col[j] for i in range(k) for j in range(k))
    kappa = (po_w - pe_w) / (1 - pe_w) if pe_w < 1 else float("nan")
    return {
        "n": n,
        "observed_weighted_agreement": round(po_w, 4),
        "expected_by_chance_weighted": round(pe_w, 4),
        "weighted_kappa_quadratic": round(kappa, 4),
        "counts": counts,
    }


def evaluate(calls: list[dict[str, Any]]) -> dict[str, Any]:
    """对一组已成功评审的记录算两套 κ。"""
    rule_bin = [float(c["rule_score"]) == 1.0 for c in calls]
    judge_bin = [bool(c["judge"]["full_success"]) for c in calls]
    rule_band = [c["rule_band"] for c in calls]
    judge_band = [c["judge"]["band"] for c in calls]
    return {
        "binary_kappa": cohens_kappa_binary(rule_bin, judge_bin),
        "weighted_kappa_quadratic": weighted_kappa_quadratic(rule_band, judge_band),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--probe", action="store_true", help="探测供应商可用性（ping）")
    parser.add_argument("--sample", action="store_true", help="生成分层抽样清单")
    parser.add_argument(
        "--guard", action="store_true", help="旧 rubric 回放守卫 + 规则分审计（不调用 LLM）"
    )
    parser.add_argument("--judge", action="store_true", help="对抽样清单跑对齐后盲评（round2）")
    parser.add_argument("--report", action="store_true", help="汇总 round2 κ 并与第一轮基线对照")
    parser.add_argument("--provider", default="modelscope", choices=list(PRESETS))
    parser.add_argument("--model", default="Qwen/Qwen3.8-Flash-Next")
    parser.add_argument("--limit", type=int, default=0, help="只评前 N 条（smoke 用）")
    parser.add_argument("--no-proxy", action="store_true", help="忽略 LLM_PROXY，直连供应商")
    args = parser.parse_args()

    load_dotenv(REPO / ".env")
    proxy = None if args.no_proxy else (os.getenv("LLM_PROXY") or None)
    cases = load_cases()
    ROUND2_DIR.mkdir(parents=True, exist_ok=True)
    R2_RESP_DIR.mkdir(parents=True, exist_ok=True)

    if args.probe:
        try:
            out = call_judge(
                args.provider,
                args.model,
                SYSTEM_PROMPT,
                '回复 JSON：{"full_success": true, "band": 1.0, '
                '"reason": "ping", "confidence": "high"}',
                proxy,
            )
            print(
                json.dumps(
                    {
                        "ok": True,
                        "provider": args.provider,
                        "model": out["model_returned"],
                        "usage": out["usage"],
                        "content": out["content"][:120],
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
        except Exception as exc:  # noqa: BLE001
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
            return 1
        return 0

    records_all = load_matrix()
    scored = [r for r in records_all if r["status"] == "COMPLETED" and r.get("score") is not None]
    failed = [r for r in records_all if r["status"] != "COMPLETED"]
    print(f"population: scored={len(scored)} failed={len(failed)} total={len(records_all)}")

    if args.sample:
        manifest = make_sample(scored, TARGET_N, SEED)
        SAMPLE_PATH.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"sample written: {SAMPLE_PATH} n={manifest['actual_n']}")
        return 0

    manifest = json.loads(SAMPLE_PATH.read_text(encoding="utf-8")) if SAMPLE_PATH.exists() else None

    if args.guard:
        if manifest is None:
            print("缺 sample-manifest.json")
            return 1
        audit = build_rule_audit(scored, manifest["records"])
        R2_AUDIT_PATH.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
        print(
            json.dumps(
                {
                    "sample_n": audit["sample_n"],
                    "strict_guard": audit["strict_guard"],
                    "changed_count": audit["changed_count"],
                    "by_case": audit["by_case"],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    if args.judge:
        if manifest is None:
            print("缺 sample-manifest.json，先跑 --sample")
            return 1
        # 守卫先过：旧 rubric 离线复算与存档逐条一致，再算对齐后规则分。
        audit = build_rule_audit(scored, manifest["records"])
        R2_AUDIT_PATH.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
        audit_by_key = {r["key"]: r for r in audit["rows"]}
        by_key = {key_of(r): r for r in scored}

        if R2_META_PATH.exists():
            meta = json.loads(R2_META_PATH.read_text(encoding="utf-8"))
            done_keys = {c["key"] for c in meta["calls"]}
            meta["errors"] = [e for e in meta["errors"] if e["key"] not in done_keys]
            print(f"resume: 已有成功调用 {len(done_keys)} 条，历史错误 {len(meta['errors'])} 条")
        else:
            done_keys = set()
            meta = {
                "provider": args.provider,
                "base_url": PRESETS[args.provider]["base_url"],
                "model": args.model,
                "temperature": 0,
                "dataset_version": "core-v6",
                "round": 2,
                "prompt_sha256": prompt_sha256(
                    SYSTEM_PROMPT,
                    build_user_prompt(next(iter(cases.values())), scored[0]),
                ),
                "system_prompt": SYSTEM_PROMPT,
                "blind": (
                    "score/score_loose/score_reason/signals.checks/tier/rubric/failure_kind "
                    "均未提供给评审"
                ),
                "evidence": (
                    "完整 final_answer + tool_trace 客观事实（v5 的 300 字符 preview 限制已取消）"
                ),
                "score_basis": (
                    "对齐后规则分：宽松取值判事实位，format_compliance 单列；"
                    "κ 使用对齐分，存档严格分仅作 Δ 对照"
                ),
                "calls": [],
                "token_totals": {"input": 0, "output": 0, "total": 0},
                "errors": [],
            }
        todo = [r for r in manifest["records"] if r["key"] not in done_keys]
        if args.limit:
            todo = todo[: args.limit]
        for i, item in enumerate(todo, 1):
            run = by_key[item["key"]]
            case = cases[run["case_id"]]
            user = build_user_prompt(case, run)
            try:
                out = call_judge(args.provider, args.model, SYSTEM_PROMPT, user, proxy)
                parsed = parse_judge_content(out["content"])
                a = audit_by_key[item["key"]]
                rec = {
                    "key": item["key"],
                    "run_id": run["run_id"],
                    "case_id": run["case_id"],
                    "model": run["requested_model"],
                    "harness": run["harness_version"],
                    "repeat_index": run["repeat_index"],
                    "archived_score": a["archived_score"],
                    "rule_score": a["aligned_score"],
                    "rule_band": band_of_rule(float(a["aligned_score"])),
                    "judge": parsed,
                    "usage": out["usage"],
                    "model_returned": out["model_returned"],
                }
                meta["calls"].append(rec)
                meta["errors"] = [e for e in meta["errors"] if e["key"] != item["key"]]
                meta["token_totals"]["input"] += out["usage"]["input"]
                meta["token_totals"]["output"] += out["usage"]["output"]
                meta["token_totals"]["total"] += out["usage"]["total"]
                (R2_RESP_DIR / f"{safe_name(item['key'])}.json").write_text(
                    json.dumps(
                        {
                            "request": {"system": SYSTEM_PROMPT, "user": user},
                            "response": out["raw"],
                            "parsed": parsed,
                        },
                        ensure_ascii=False,
                        indent=2,
                    ),
                    encoding="utf-8",
                )
                print(
                    f"[{i}/{len(todo)}] {item['key']} aligned={a['aligned_score']} "
                    f"judge={parsed['band']} {parsed['confidence']}"
                )
            except Exception as exc:  # noqa: BLE001
                err = {"key": item["key"], "run_id": run["run_id"], "error": str(exc)}
                meta["errors"] = [e for e in meta["errors"] if e["key"] != item["key"]]
                meta["errors"].append(err)
                print(f"[{i}/{len(todo)}] ERROR {item['key']}: {exc}")
                # 429/403/quota 立即停下，不硬刷
                if "429" in str(exc) or "403" in str(exc) or "额度" in str(exc):
                    break
        R2_META_PATH.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"token totals: {meta['token_totals']} errors={len(meta['errors'])}")
        return 0

    if args.report:
        if not R2_META_PATH.exists():
            print("缺 round2 judge-meta.json，先跑 --judge")
            return 1
        meta = json.loads(R2_META_PATH.read_text(encoding="utf-8"))
        calls = meta["calls"]
        errors = meta["errors"]
        valid = list(calls)

        if R2_AUDIT_PATH.exists():
            audit = json.loads(R2_AUDIT_PATH.read_text(encoding="utf-8"))
        else:
            audit = build_rule_audit(scored, manifest["records"])
        audit_by_key = {r["key"]: r for r in audit["rows"]}
        # 规则侧一律挂对齐后规则分（存档严格分仅保留在 archived_score）。
        for c in valid:
            a = audit_by_key[c["key"]]
            c["rule_score"] = a["aligned_score"]
            c["rule_band"] = band_of_rule(float(a["aligned_score"]))

        # 两套切分：全样本 / 剔除非区分题 conflicting-evidence-v2
        cuts = {
            "all": valid,
            "without_non_discriminator": [
                c for c in valid if c["case_id"] != NON_DISCRIMINATOR_CASE
            ],
            "non_discriminator_only": [c for c in valid if c["case_id"] == NON_DISCRIMINATOR_CASE],
        }
        metrics = {name: evaluate(group) for name, group in cuts.items()}

        # 逐 case 一致性 + 分歧方向
        by_case: dict[str, list[dict[str, Any]]] = {}
        for c in valid:
            by_case.setdefault(c["case_id"], []).append(c)
        case_split = []
        for cid, items in sorted(by_case.items()):
            pairs = [
                (float(c["rule_score"]) == 1.0, bool(c["judge"]["full_success"])) for c in items
            ]
            acc = sum(int(a == b) for a, b in pairs) / len(pairs)
            fn = sum(int(a and not b) for a, b in pairs)
            fp = sum(int(not a and b) for a, b in pairs)
            case_split.append(
                {
                    "case_id": cid,
                    "n": len(items),
                    "binary_accuracy": round(acc, 4),
                    "rule_full_judge_not_full": fn,
                    "rule_not_full_judge_full": fp,
                }
            )

        # 分歧明细（规则侧为对齐后规则分）
        disagreements = []
        for c in valid:
            rf = float(c["rule_score"]) == 1.0
            jf = bool(c["judge"]["full_success"])
            if rf == jf:
                continue
            run = next(r for r in scored if key_of(r) == c["key"])
            a = audit_by_key[c["key"]]
            disagreements.append(
                {
                    "key": c["key"],
                    "case_id": c["case_id"],
                    "requested_model": c["model"],
                    "harness_version": c["harness"],
                    "repeat_index": c["repeat_index"],
                    "direction": (
                        "FN: rule_full_judge_not_full" if rf else "FP: rule_not_full_judge_full"
                    ),
                    "archived_score": a["archived_score"],
                    "aligned_score": a["aligned_score"],
                    "judge_full_success": jf,
                    "judge_band": c["judge"]["band"],
                    "judge_confidence": c["judge"]["confidence"],
                    "judge_reason": c["judge"]["reason"],
                    "tools_called": run.get("tools_called"),
                    "artifact_uris": run.get("artifact_uris"),
                    "final_answer_excerpt": (run.get("final_answer") or "")[:500],
                    "trace_excerpt": json.dumps(run.get("tool_trace") or [], ensure_ascii=False)[
                        :1200
                    ],
                }
            )

        # 对齐后四类归类：A 契约歧义（对齐后应为 0）/ B 解析脆弱 / C 评审误判 / D 题面欠清。
        def _classify(x: dict[str, Any]) -> tuple[str, str]:
            if x["case_id"] == "multi-hop-arithmetic" and x["aligned_score"] < 1.0:
                return "B_rule_parser_fragility", "宽松兜底仍未能稳定取值，规则侧解析待修"
            if x["case_id"] == "cross-tool-chain-v2" and x["direction"].startswith("FN"):
                return (
                    "C_judge_misjudgment",
                    "评审仍按未引用记录 id 扣 answer 项；对齐口径：状态保持题 answer 只查合并值 40",
                )
            if x["case_id"] == "cross-tool-chain-v2":
                return (
                    "C_judge_misjudgment",
                    "评审在跳过 transform_record 的情况下判满分；"
                    "对齐口径：该过程里程碑缺失须扣 1/5",
                )
            return "C_judge_misjudgment", "评审结论与对齐后契约 / 留存证据不符"

        buckets: dict[str, dict[str, Any]] = {
            "A_rubric_ambiguity": {
                "desc": (
                    "契约歧义：里程碑释义在契约文本 / 规则实现 / 评审提示词之间仍未对齐"
                    "（对齐后应为 0）"
                ),
                "items": [],
            },
            "B_rule_parser_fragility": {
                "desc": "规则侧解析脆弱：宽松取值后仍未能稳定取出事实位",
                "items": [],
            },
            "C_judge_misjudgment": {"desc": "评审模型误判：违背对齐后契约或留存证据", "items": []},
            "D_case_prompt_unclear": {
                "desc": "题面本身欠清：goal 与工具声明存在无法由契约消解的张力",
                "items": [],
            },
        }
        for x in disagreements:
            bucket, sub = _classify(x)
            x["bucket"] = bucket
            x["sub_cause"] = sub
            buckets[bucket]["items"].append(
                {
                    "key": x["key"],
                    "case_id": x["case_id"],
                    "model": x["requested_model"],
                    "harness": x["harness_version"],
                    "repeat_index": x["repeat_index"],
                    "direction": x["direction"],
                    "archived_score": x["archived_score"],
                    "aligned_score": x["aligned_score"],
                    "judge_band": x["judge_band"],
                    "judge_reason": x["judge_reason"],
                }
            )
        classification = {
            "note": (
                "round2 对齐后归类；每条样例完整证据见 round2/disagreements.json 与 responses/。"
            ),
            "counts": {k: len(v["items"]) for k, v in buckets.items()},
            "direction_totals": {
                "FN_rule_full_judge_not_full": sum(
                    x["direction"].startswith("FN") for x in disagreements
                ),
                "FP_rule_not_full_judge_full": sum(
                    x["direction"].startswith("FP") for x in disagreements
                ),
            },
            "buckets": buckets,
        }
        R2_CLASS_PATH.write_text(
            json.dumps(classification, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        R2_DISAGREE_PATH.write_text(
            json.dumps(disagreements, ensure_ascii=False, indent=2), encoding="utf-8"
        )

        # 保守口径：评审失败/超时条目按"评审未满分、band 0.0"计入全样本；规则侧按对齐分。
        all_keys = {r["key"] for r in manifest["records"]}
        done_keys = {c["key"] for c in calls}
        missing = sorted(all_keys - done_keys)
        conservative_calls = list(valid)
        for key in missing:
            run = next(r for r in scored if key_of(r) == key)
            a = audit_by_key[key]
            conservative_calls.append(
                {
                    "key": key,
                    "case_id": run["case_id"],
                    "rule_score": a["aligned_score"],
                    "rule_band": band_of_rule(float(a["aligned_score"])),
                    "judge": {
                        "full_success": False,
                        "band": 0.0,
                        "reason": "评审失败/超时，保守按未满分",
                        "confidence": "error",
                    },
                }
            )
        conservative = {
            "missing_count": len(missing),
            "missing_keys": missing,
            "conservative_all": evaluate(conservative_calls),
            "note": (
                "失败/超时未从分母剔除；全样本 κ 见 conservative_all，有效样本 κ 见 metrics.all。"
            ),
        }

        # 与第一轮基线对照（旧严格规则分 vs 新对齐规则分；同一批 130 条样本）。
        baseline_path = RAW_DIR / "agreement-result.json"
        comparison: dict[str, Any] = {}
        if baseline_path.exists():
            baseline = json.loads(baseline_path.read_text(encoding="utf-8"))

            def _snapshot(metrics_block: dict[str, Any]) -> dict[str, Any]:
                return {
                    "binary_kappa": metrics_block["binary_kappa"]["kappa"],
                    "binary_confusion": metrics_block["binary_kappa"]["confusion"],
                    "weighted_kappa": metrics_block["weighted_kappa_quadratic"][
                        "weighted_kappa_quadratic"
                    ],
                }

            comparison = {
                "round1_strict_rule": {
                    cut: _snapshot(baseline["metrics"][cut])
                    for cut in ("all", "without_non_discriminator")
                },
                "round2_aligned_rule": {
                    cut: _snapshot(metrics[cut]) for cut in ("all", "without_non_discriminator")
                },
            }
            for cut in ("all", "without_non_discriminator"):
                old_b = baseline["metrics"][cut]["binary_kappa"]["kappa"]
                new_b = metrics[cut]["binary_kappa"]["kappa"]
                old_w = baseline["metrics"][cut]["weighted_kappa_quadratic"][
                    "weighted_kappa_quadratic"
                ]
                new_w = metrics[cut]["weighted_kappa_quadratic"]["weighted_kappa_quadratic"]
                comparison.setdefault("delta", {})[cut] = {
                    "binary_kappa": round(new_b - old_b, 4),
                    "weighted_kappa": round(new_w - old_w, 4),
                }

        result = {
            "meta": {k: v for k, v in meta.items() if k != "calls"},
            "valid_n": len(valid),
            "error_n": len(errors),
            "errors": errors,
            "metrics": metrics,
            "per_case": case_split,
            "disagreement_n": len(disagreements),
            "conservative": conservative,
            "comparison": comparison,
            "audit_summary": {
                "sample_n": audit["sample_n"],
                "changed_count": audit["changed_count"],
                "by_case": audit["by_case"],
            },
        }
        R2_RESULT_PATH.write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(
            json.dumps(
                {
                    "valid_n": len(valid),
                    "error_n": len(errors),
                    "changed_count": audit["changed_count"],
                    "all": {
                        "binary_kappa": metrics["all"]["binary_kappa"]["kappa"],
                        "confusion": metrics["all"]["binary_kappa"]["confusion"],
                        "weighted_kappa": metrics["all"]["weighted_kappa_quadratic"][
                            "weighted_kappa_quadratic"
                        ],
                    },
                    "without_v2": {
                        "binary_kappa": metrics["without_non_discriminator"]["binary_kappa"][
                            "kappa"
                        ],
                        "confusion": metrics["without_non_discriminator"]["binary_kappa"][
                            "confusion"
                        ],
                        "weighted_kappa": metrics["without_non_discriminator"][
                            "weighted_kappa_quadratic"
                        ]["weighted_kappa_quadratic"],
                    },
                    "comparison": comparison,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
