from benchmark.cases.core import CORE_CASES
from benchmark.runners.live import extract_json, score


def case(case_id: str):
    return next(c for c in CORE_CASES if c.id == case_id)


def test_extract_json_handles_fenced_and_bare_objects():
    assert extract_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert extract_json('noise {"b": 2} more') == {"b": 2}
    assert extract_json("not json") is None
    assert extract_json("[1, 2]") is None


def test_json_schema_case_scores_only_on_parseable_object():
    structured = case("structured-report")
    assert score(structured, '{"title": "x", "body": "y"}')[0] == 1.0
    assert score(structured, "plain text")[0] == 0.0


def test_artifact_case_requires_reference():
    large = case("large-tool-result")
    assert score(large, "see artifact://tenant-a/report.json")[0] == 1.0
    assert score(large, "done")[0] == 0.0


def test_milestone_cases_stay_unscored_rather_than_fake_a_pass():
    research = case("research-multistep")
    value, reason = score(research, "I retrieved sources and wrote a report.")
    assert value is None
    assert "unscored" in reason
