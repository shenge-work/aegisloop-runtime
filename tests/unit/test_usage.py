from aegisloop.domain.usage import normalize_usage


def test_cached_tokens_are_kept_only_when_the_provider_reports_them() -> None:
    usage = normalize_usage(
        {
            "prompt_tokens": 100,
            "completion_tokens": 20,
            "total_tokens": 120,
            "prompt_tokens_details": {"cached_tokens": 40},
        }
    )
    assert usage["input_tokens"] == 100
    assert usage["cached_input_tokens"] == 40


def test_missing_cache_details_stay_missing_not_zero() -> None:
    usage = normalize_usage({"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15})
    assert "cached_input_tokens" not in usage
