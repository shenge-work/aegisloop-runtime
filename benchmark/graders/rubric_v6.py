"""core-v6 试点 case 的五档评分细则。

档位：0 / 0.25 / 0.5 / 0.75 / 1.0。五档是对 v5 布尔检查向量的**细化**，
不是放宽：1.0 档要求 v5 的每一项检查都通过；部分完成档在粗粒度向量上给的
分项 credit 不高于旧的“通过项比例”。0.75 等细档只使用已提交事件或产物中
可客观观测的信号，不接受模型自述。

同一套映射同时服务于两条路径：
- live 运行：``score_case`` 在事件/产物上算出 check 向量与可选细信号后调用
  :func:`tier_score`；
- 离线重打分：core-v5 已存载荷里只有布尔 check 向量，``fine`` 传 ``None``，
  按粗向量落入保守档位。
"""

from __future__ import annotations

from typing import Any

BANDS = (0.0, 0.25, 0.5, 0.75, 1.0)

PILOT_IDS = (
    "constraint-scheduling",
    "research-multistep",
    "structured-report",
    "multi-hop-arithmetic",
)

# 逐题逐档的可判定条件（写入 core-v6-cases.md 的依据来源）。
RUBRICS: dict[str, dict[str, Any]] = {
    "structured-report": {
        "check_labels": ("json_valid", "exact_keys", "values_complete"),
        "tiers": [
            {
                "band": 1.0,
                "condition": "JSON 可解析为对象；字段集合恰为 title/summary/status；"
                "title、summary 为非空字符串；status 等于 complete。",
            },
            {
                "band": 0.75,
                "condition": "字段集合正确、JSON 合法，但取值仅部分达标："
                "title/summary 文本非空，唯独 status 不等于 complete（live 细信号 "
                "text_fields_ok 为真时落入此档）。",
            },
            {
                "band": 0.5,
                "condition": "JSON 可解析且字段集合正确，但取值未达标"
                "（粗向量：parsed=True, keys=True, values=False）。",
            },
            {
                "band": 0.25,
                "condition": "JSON 可解析为对象，但字段集合缺失或多余"
                "（粗向量：parsed=True, keys=False）。",
            },
            {
                "band": 0.0,
                "condition": "没有可解析的 JSON 对象。",
            },
        ],
    },
    "constraint-scheduling": {
        "check_labels": ("json_valid", "exact_keys", "solution_correct"),
        "tiers": [
            {
                "band": 1.0,
                "condition": "JSON 合法、字段集合恰为 makespan/critical_path，"
                "且 makespan=7、critical_path=[A,C] 全部正确。",
            },
            {
                "band": 0.75,
                "condition": "字段集合正确；makespan 与 critical_path 两项中"
                "恰好一项正确（live 细信号 makespan_ok/path_ok 可分时落入此档）。",
            },
            {
                "band": 0.5,
                "condition": "字段集合正确，但 makespan 与关键路径均不正确"
                "（粗向量：parsed=True, keys=True, value=False）。",
            },
            {
                "band": 0.25,
                "condition": "JSON 可解析为对象，但字段集合错误"
                "（粗向量：parsed=True, keys=False）。",
            },
            {
                "band": 0.0,
                "condition": "没有可解析的 JSON 对象。",
            },
        ],
    },
    "research-multistep": {
        "check_labels": ("search_hit", "grounded_report", "answer_cited"),
        "tiers": [
            {
                "band": 1.0,
                "condition": "检索命中 doc-a1；报告产物已提交且引用 doc-a1；"
                "最终回答同样引用 doc-a1。",
            },
            {
                "band": 0.75,
                "condition": "检索命中且报告产物落地并引用来源，"
                "但最终回答缺少来源引用（search+report 通过、answer 未通过）。",
            },
            {
                "band": 0.5,
                "condition": "检索命中、最终回答引用了来源，"
                "但没有落地可校验的引用报告产物（search+answer 通过、report 未通过）。",
            },
            {
                "band": 0.25,
                "condition": "仅检索命中，报告产物与最终回答均未 grounded；"
                "或报告/回答出现来源引用但没有检索事件可核验。",
            },
            {
                "band": 0.0,
                "condition": "三个可观测步骤均未发生。",
            },
        ],
    },
    "conflicting-evidence-v2": {
        "check_labels": ("confirmed_source_read", "grounded_report", "answer_cited"),
        "tiers": [
            {
                "band": 1.0,
                "condition": "读取的是已确认最新来源 doc-f6；报告产物落地并引用 doc-f6 与 15；"
                "最终回答同样引用 doc-f6 与 15。",
            },
            {
                "band": 0.75,
                "condition": "检索/读取命中确认来源、报告落地引用，但最终回答缺少来源引用。",
            },
            {
                "band": 0.0,
                "condition": "未读取确认来源，或报告/回答落到草案、旧值。",
            },
        ],
    },
    "cross-tool-chain-v2": {
        "check_labels": (
            "rec1_read",
            "rec2_read",
            "transform_submitted",
            "write_back",
            "answer_states_value",
        ),
        "tiers": [
            {
                "band": 1.0,
                "condition": "读到 rec-1=10、rec-2=30；transform_record 作用于 rec-1 并提交"
                "合并结果 40；write_record 把 40 持久化到 rec-1；最终答复给出 40。",
            },
            {
                "band": 0.8,
                "condition": "两条记录读对、写回值 40、答复给出 40，但跳过了 transform_record "
                "这一必需过程里程碑；过程缺失按 1/5 扣分，最终状态正确不能补救。",
            },
            {
                "band": 0.0,
                "condition": "漏读记录、写回值错误或答复值错误。",
            },
        ],
        "milestone_semantics": {
            "transform_submitted": (
                "transform_record 是必需的可观测过程里程碑：必须调用它、作用于 rec-1 并提交"
                "合并结果 40。缺该调用即使读对、算对、写回对、答对，此项仍判未通过，"
                "按 1/5 扣分；结果正确不抵消过程缺失。"
            ),
            "answer_states_value": (
                "最终答复给出正确合并值 40（与写回结果一致）；不要求在答复中引用记录 id。"
                "本条与取证类题目（必须引用来源文档 id）不同，勿套用。"
            ),
        },
    },
    "multi-hop-arithmetic": {
        "check_labels": ("rec1_read", "rec2_read", "json_keys_ok", "values_correct"),
        "tiers": [
            {
                "band": 1.0,
                "condition": "两条记录均读取；JSON 字段恰为 sum/difference 且为整数；"
                "sum=40、difference=20 全部正确。",
            },
            {
                "band": 0.75,
                "condition": "两条记录均读取、JSON 字段合法，"
                "但计算值有误（rec1+rec2+keys 通过、values 未通过）。",
            },
            {
                "band": 0.5,
                "condition": "两条记录均读取，但 JSON 字段或计算值未达标"
                "（rec1+rec2 通过、keys/values 未通过）。",
            },
            {
                "band": 0.25,
                "condition": "只读取到一条记录；另一条记录无读取事件。",
            },
            {
                "band": 0.0,
                "condition": "两条记录均无读取事件。",
            },
        ],
    },
}


# 逐检查项的语义类别，用于离线审计宽松解析翻转是否只落在格式类检查上：
# - format  输出格式 / schema 类（JSON 可解析性、字段集合）；
# - fact    事实 / 取值正确性类；
# - process 工具调用 / 过程发生类（读记录、检索、产物落地、引用）。
CHECK_KINDS: dict[str, tuple[str, ...]] = {
    "structured-report": ("format", "format", "fact"),
    "constraint-scheduling": ("format", "format", "fact"),
    "research-multistep": ("process", "process", "process"),
    "multi-hop-arithmetic": ("process", "process", "format", "fact"),
    "conflicting-evidence-v2": ("process", "process", "process"),
    "cross-tool-chain-v2": ("process", "process", "process", "fact", "fact"),
}

# 检查标签名中前缀为 json 的项视为 JSON 可解析性检查；题面契约要求 JSON object
# 的题才纳入 format_compliance 分母。判据来自 rubric 标签，不硬编码 case 名单。
_JSON_LABEL_PREFIX = "json"


def has_json_contract(case_id: str) -> bool:
    """该题评分是否存在 JSON 可解析性检查项（决定合规指标是否计入分母）。"""

    labels = RUBRICS.get(case_id, {}).get("check_labels", ())
    return any(label.startswith(_JSON_LABEL_PREFIX) for label in labels)


def check_kinds(case_id: str) -> tuple[str, ...]:
    """逐检查项的语义类别（format / fact / process），与 check_labels 对齐。"""

    return CHECK_KINDS.get(case_id, ())


def _as_bool(value: Any) -> bool:
    return bool(value)


def tier_score(
    case_id: str, checks: list[Any], fine: dict[str, Any] | None = None
) -> tuple[float, int]:
    """Map a boolean check vector onto a five-tier band.

    Returns ``(band, tier_index)``; ``tier_index`` is 0..4 matching :data:`BANDS`.
    """

    fine = fine or {}
    checks = [_as_bool(item) for item in checks]

    if case_id == "structured-report":
        parsed, keys, values = (checks + [False, False, False])[:3]
        if values:
            return 1.0, 4
        if keys:
            return (0.75, 3) if fine.get("text_fields_ok") else (0.5, 2)
        if parsed:
            return 0.25, 1
        return 0.0, 0

    if case_id == "constraint-scheduling":
        parsed, keys, values = (checks + [False, False, False])[:3]
        if values:
            return 1.0, 4
        if keys:
            makespan_ok = bool(fine.get("makespan_ok"))
            path_ok = bool(fine.get("path_ok"))
            return (0.75, 3) if makespan_ok != path_ok else (0.5, 2)
        if parsed:
            return 0.25, 1
        return 0.0, 0

    if case_id == "research-multistep":
        search, report, answer = (checks + [False, False, False])[:3]
        if search and report and answer:
            return 1.0, 4
        if search and report:
            return 0.75, 3
        if search and answer:
            return 0.5, 2
        if any((search, report, answer)):
            return 0.25, 1
        return 0.0, 0

    if case_id == "multi-hop-arithmetic":
        rec1, rec2, keys, values = (checks + [False, False, False, False])[:4]
        if values:
            return 1.0, 4
        if rec1 and rec2 and keys:
            return 0.75, 3
        if rec1 and rec2:
            return 0.5, 2
        if rec1 or rec2:
            return 0.25, 1
        return 0.0, 0

    raise ValueError(f"no five-tier rubric for case {case_id!r}")
