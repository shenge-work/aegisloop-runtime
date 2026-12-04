"""Provider presets: Bailian is the benchmark default, explicit values still win."""

import pytest
from pydantic import ValidationError

from aegisloop.core.config import Settings
from aegisloop.core.providers import (
    DEFAULT_BENCHMARK_PROVIDER,
    LEGACY_BASE_URL,
    LEGACY_MODEL,
    PRESETS,
    get_preset,
    provider_for_base_url,
    provider_names,
    resolve_endpoint,
)


def test_bailian_is_the_benchmark_default() -> None:
    assert DEFAULT_BENCHMARK_PROVIDER == "bailian"
    resolved = resolve_endpoint()
    assert resolved.provider == "bailian"
    assert resolved.base_url == "https://dashscope.aliyuncs.com/compatible-mode/v1"
    assert resolved.model == "deepseek-v4.1-flash"
    assert resolved.api_key_env == "DASHSCOPE_API_KEY"


def test_every_preset_declares_a_key_and_models() -> None:
    for name in provider_names():
        preset = get_preset(name)
        assert preset.api_key_env.endswith("_API_KEY")
        assert preset.default_model in preset.models


def test_explicit_base_and_model_beat_the_preset() -> None:
    resolved = resolve_endpoint("bailian", base_url="https://example.test/v1", model="qwen3.7-plus")
    assert resolved.base_url == "https://example.test/v1"
    assert resolved.model == "qwen3.7-plus"
    assert resolved.provider == "bailian"


def test_unknown_provider_is_rejected_with_the_choices() -> None:
    with pytest.raises(ValueError, match="unknown llm provider"):
        resolve_endpoint("typo")


def test_a_fake_provider_cannot_be_used_for_a_real_run() -> None:
    with pytest.raises(ValueError, match="cannot call a real endpoint"):
        resolve_endpoint("fake")


def test_provider_label_is_inferred_from_the_host() -> None:
    assert provider_for_base_url("https://dashscope.aliyuncs.com/compatible-mode/v1") == "bailian"
    assert provider_for_base_url("https://api-inference.modelscope.cn/v1") == "modelscope"
    assert provider_for_base_url("https://example.test/v1") is None


def test_modelscope_is_a_free_smoke_target_not_an_evidence_source() -> None:
    preset = PRESETS["modelscope"]
    assert "无 SLA" in preset.note
    assert preset.base_url == "https://api-inference.modelscope.cn/v1"


def test_dashscope_presets_disable_thinking() -> None:
    # Thinking on made "pong" cost 6039 completion tokens; off cost 3.
    for name in ("bailian", "modelscope"):
        assert PRESETS[name].extra_body == {"enable_thinking": False}
        assert resolve_endpoint(name).extra_body == {"enable_thinking": False}


def test_every_preset_has_an_empty_switch_by_default() -> None:
    assert PRESETS["aihubmix"].extra_body == {}
    assert PRESETS["deepseek"].extra_body == {}


def test_settings_fill_endpoint_from_the_selected_preset() -> None:
    settings = Settings(_env_file=None, llm_provider="bailian", llm_api_key="test-key")
    assert settings.llm_base_url == "https://dashscope.aliyuncs.com/compatible-mode/v1"
    assert settings.llm_model == "deepseek-v4.1-flash"


def test_settings_keep_an_explicit_endpoint() -> None:
    settings = Settings(
        _env_file=None,
        llm_provider="bailian",
        llm_base_url="https://aihubmix.com/v1",
        llm_model="deepseek-v4.1-flash-1017",
    )
    assert settings.llm_base_url == "https://aihubmix.com/v1"
    assert settings.llm_model == "deepseek-v4.1-flash-1017"


def test_default_settings_keep_the_legacy_mock_endpoint() -> None:
    settings = Settings(_env_file=None)
    assert settings.llm_provider == "fake"
    assert settings.llm_base_url == LEGACY_BASE_URL
    assert settings.llm_model == LEGACY_MODEL


def test_an_unknown_settings_provider_is_rejected() -> None:
    with pytest.raises(ValidationError, match="llm_provider must be one of"):
        Settings(_env_file=None, llm_provider="openrouter-but-typo")
