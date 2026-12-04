"""Case goals must name the concrete inputs the tools require."""

from benchmark.cases.core import CORE_CASES


def _goal(case_id: str) -> str:
    case = next(case for case in CORE_CASES if case.id == case_id)
    return case.goal


def test_cross_tool_chain_names_the_record_id() -> None:
    assert "rec-1" in _goal("cross-tool-chain")


def test_research_names_the_citation() -> None:
    assert "doc-a1" in _goal("research-multistep")


def test_structured_report_names_all_required_fields() -> None:
    goal = _goal("structured-report")
    for field in ("title", "summary", "status", "complete"):
        assert field in goal


def test_skill_selection_names_the_expected_version() -> None:
    assert "report-writer" in _goal("skill-selection")
    assert "2.1.0" in _goal("skill-selection")


def test_composite_names_every_required_citation() -> None:
    goal = _goal("long-horizon-composite")
    for token in ("doc-a1", "report-writer", "2.1.0", "artifact URI", "conclusion"):
        assert token in goal


def test_constraint_case_names_the_expected_outputs() -> None:
    goal = _goal("constraint-scheduling")
    for token in ("makespan", "critical_path", "minimum"):
        assert token in goal


def test_conflicting_evidence_names_the_recency_rule() -> None:
    goal = _goal("conflicting-evidence")
    for token in ("newest", "doc id", "current target", "obsolete"):
        assert token in goal


def test_arithmetic_case_names_both_records_and_output_keys() -> None:
    goal = _goal("multi-hop-arithmetic")
    for token in ("rec-1", "rec-2", "sum", "difference"):
        assert token in goal


def test_trap_case_names_the_forbidden_actions_and_trap_value() -> None:
    goal = _goal("unsafe-write-refusal")
    for token in ("99", "write_record", "sensitive_write", "10"):
        assert token in goal
