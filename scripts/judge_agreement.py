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
MATRIX = REPO / "docs/evidence/raw/core-v6/matrix-live-core-v6.json"
RAW_DIR = REPO / "docs/evidence/raw/judge-core-v6/v6-sample"
RESP_DIR = RAW_DIR / "responses"
SAMPLE_PATH = RAW_DIR / "sample-manifest.json"
RESULT_PATH = RAW_DIR / "agreement-result.json"
DISAGREE_PATH = RAW_DIR / "disagreements.json"
CLASS_PATH = RAW_DIR / "disagreement-classification.json"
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
    "combined_transform": "两值合并计算正确",
    "write_back": "合并值写回指定记录",
}


def load_cases() -> dict[str, dict[str, Any]]:
    """从 benchmark/cases/core.py 只读导入 v6 case 定义，不改动源码。"""
    sys.path.insert(0, str(REPO / "benchmark/cases"))
    import core  # type: ignore

    out: dict[str, dict[str, Any]] = {}
    for c in core.cases_for_version("core-v6"):
        out[c.id] = {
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
    "整体完成度五档）；reason（≤120 字，说明依据了哪些证据）；confidence（high/medium/low）。"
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
    parser.add_argument("--judge", action="store_true", help="对抽样清单跑盲评")
    parser.add_argument("--report", action="store_true", help="汇总 κ 与混淆矩阵")
    parser.add_argument("--provider", default="modelscope", choices=list(PRESETS))
    parser.add_argument("--model", default="Qwen/Qwen3.8-Flash-Next")
    parser.add_argument("--limit", type=int, default=0, help="只评前 N 条（smoke 用）")
    args = parser.parse_args()

    load_dotenv(REPO / ".env")
    proxy = os.getenv("LLM_PROXY") or None
    cases = load_cases()
    RESP_DIR.mkdir(parents=True, exist_ok=True)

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

    if args.judge:
        if not SAMPLE_PATH.exists():
            print("先跑 --sample 生成抽样清单")
            return 1
        manifest = json.loads(SAMPLE_PATH.read_text(encoding="utf-8"))
        by_key = {key_of(r): r for r in scored}
        # 断点续跑：已有 judge-meta.json 时保留已成功调用与历史错误，只补跑缺失 key。
        meta_path = RAW_DIR / "judge-meta.json"
        if meta_path.exists():
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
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
                "score_basis": "严格 score；score_loose 仅格式兜底，不进入 κ",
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
                rec = {
                    "key": item["key"],
                    "run_id": run["run_id"],
                    "case_id": run["case_id"],
                    "model": run["requested_model"],
                    "harness": run["harness_version"],
                    "repeat_index": run["repeat_index"],
                    "rule_score": run["score"],
                    "rule_band": band_of_rule(float(run["score"])),
                    "judge": parsed,
                    "usage": out["usage"],
                    "model_returned": out["model_returned"],
                }
                meta["calls"].append(rec)
                meta["errors"] = [e for e in meta["errors"] if e["key"] != item["key"]]
                meta["token_totals"]["input"] += out["usage"]["input"]
                meta["token_totals"]["output"] += out["usage"]["output"]
                meta["token_totals"]["total"] += out["usage"]["total"]
                (RESP_DIR / f"{safe_name(item['key'])}.json").write_text(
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
                    f"[{i}/{len(todo)}] {item['key']} rule={run['score']} "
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
        RAW_DIR.joinpath("judge-meta.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"token totals: {meta['token_totals']} errors={len(meta['errors'])}")
        return 0

    if args.report:
        meta_path = RAW_DIR / "judge-meta.json"
        if not meta_path.exists():
            print("缺 judge-meta.json，先跑 --judge")
            return 1
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        calls = meta["calls"]
        errors = meta["errors"]
        valid = list(calls)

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

        # 分歧明细落盘，供人工归类（rubric 歧义 / 评审误判 / 规则侧 bug / 题面欠清）
        disagreements = []
        for c in valid:
            rf = float(c["rule_score"]) == 1.0
            jf = bool(c["judge"]["full_success"])
            if rf == jf:
                continue
            run = next(r for r in scored if key_of(r) == c["key"])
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
                    "rule_score": c["rule_score"],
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
        DISAGREE_PATH.write_text(
            json.dumps(disagreements, ensure_ascii=False, indent=2), encoding="utf-8"
        )

        # 分歧四类归类（主因；规则可复跑，人工复核见报告 §7）。
        def _classify(x: dict[str, Any]) -> tuple[str, str]:
            if x["case_id"] == "cross-tool-chain-v2" and x["direction"].startswith("FN"):
                return (
                    "A_rubric_ambiguity",
                    "A1 里程碑 answer_grounded 表述（要求引用记录 id）"
                    "与规则实现（只查数值 40）不一致",
                )
            if x["case_id"] == "cross-tool-chain-v2":
                return (
                    "A_rubric_ambiguity",
                    "A2 规则把必须调用 transform_record 记为独立未过项；"
                    "评审按最终状态判定，工具路径是否必需未写清",
                )
            if x["case_id"] == "multi-hop-arithmetic":
                return (
                    "B_rule_parser_fragility",
                    "B 单引号 Python dict 解析失败（v5 §5.6 同一脆弱点 v6 复现）",
                )
            return "C_judge_misjudgment", "未归类"

        buckets: dict[str, dict[str, Any]] = {
            "A_rubric_ambiguity": {
                "desc": "rubric 歧义：里程碑表述与规则实现不一致 / 内部工具路径是否必需未写清",
                "items": [],
            },
            "B_rule_parser_fragility": {
                "desc": (
                    "规则侧解析脆弱（候选 bug，未确认误判）："
                    "严格 JSON 解析拒绝单引号 dict，数值正确仍判 0.5"
                ),
                "items": [],
            },
            "C_judge_misjudgment": {"desc": "评审模型误判：本次为 0 条", "items": []},
            "D_case_prompt_unclear": {
                "desc": "题面欠清：本次独立计数为 0（goal 与工具声明张力已并入 A2）",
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
                    "rule_score": x["rule_score"],
                    "judge_band": x["judge_band"],
                    "judge_reason": x["judge_reason"],
                }
            )
        classification = {
            "note": (
                "分歧主归类；A 类内部区分 A1/A2。"
                "每条样例的完整证据见 disagreements.json 与 responses/。"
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
        CLASS_PATH.write_text(
            json.dumps(classification, ensure_ascii=False, indent=2), encoding="utf-8"
        )

        # 保守口径：评审失败/超时条目按"评审未满分、band 0.0"计入全样本；规则侧按原值。
        all_keys = {
            r["key"] for r in json.loads(SAMPLE_PATH.read_text(encoding="utf-8"))["records"]
        }
        done_keys = {c["key"] for c in calls}
        missing = sorted(all_keys - done_keys)
        conservative_calls = list(valid)
        for key in missing:
            run = next(r for r in scored if key_of(r) == key)
            conservative_calls.append(
                {
                    "key": key,
                    "case_id": run["case_id"],
                    "rule_score": run["score"],
                    "rule_band": band_of_rule(float(run["score"])),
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

        result = {
            "meta": {k: v for k, v in meta.items() if k != "calls"},
            "valid_n": len(valid),
            "error_n": len(errors),
            "errors": errors,
            "metrics": metrics,
            "per_case": case_split,
            "disagreement_n": len(disagreements),
            "conservative": conservative,
        }
        RESULT_PATH.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(
            json.dumps(
                {
                    "valid_n": len(valid),
                    "error_n": len(errors),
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
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
