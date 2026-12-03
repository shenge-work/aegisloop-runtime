from benchmark.cases.core import CORE_CASES
from benchmark.runners.live import extract_json, score


def case(case_id: str):
    return next(c for c in CORE_CASES if c.id == case_id)


def test_extract_json_handles_fenced_and_bare_objects():
    assert extract_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert extract_json('noise {"b": 2} more') == {"b": 2}
    assert extract_json("not json") is None
    assert extract_json("[1, 2]") is None


def test_json_schema_case_requires_exact_fields_and_status():
    structured = case("structured-report")
    assert score(structured, '{"title":"x","summary":"y","status":"complete"}')[0] == 1.0
    assert score(structured, '{"title": "x", "body": "y"}')[0] == 0.0
    assert score(structured, '{"title":"x","summary":"y","status":"done"}')[0] == 0.0
    assert score(structured, "plain text")[0] == 0.0


def test_artifact_case_is_unscored_without_committed_events():
    large = case("large-tool-result")
    value, reason = score(large, "see artifact://tenant-a/report.json")
    assert value is None
    assert "unscored" in reason


def test_milestone_cases_stay_unscored_rather_than_fake_a_pass():
    research = case("research-multistep")
    value, reason = score(research, "I retrieved sources and wrote a report.")
    assert value is None
    assert "unscored" in reason


def test_quota_notice_is_not_a_pass():
    from benchmark.runners.live import quota_notice

    notice = (
        "Sorry, to prevent abuse of free resources, accounts that have not been "
        "recharged can only try 10 times. You can increase the free quota after "
        "recharging: https://console.aihubmix.com/topup"
    )
    assert quota_notice(notice) is True
    assert quota_notice("pong") is False
