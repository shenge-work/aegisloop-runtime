"""Presets for OpenAI-compatible model endpoints.

Every entry here speaks the OpenAI Chat Completions wire format, so one adapter
(`infrastructure/models/openai_compat.py`) can drive all of them. A preset only
pins three things that are easy to get wrong: the base URL, the default model id
and the environment variable that usually carries the key.

No network call happens in this module. `docs/benchmark-relay.md` records the
pricing and quota facts behind these choices.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# Benchmark CLIs default to Alibaba Cloud Bailian: it sells both DeepSeek and
# Qwen under one key, bills in CNY per token, and gives every model a free
# quota. ModelScope is free but quota-metered and has no SLA, so it is a smoke
# target, not an evidence source.
DEFAULT_BENCHMARK_PROVIDER = "bailian"

# Values used before provider presets existed. They stay as the fallback for the
# fake/deterministic providers so nothing that never calls a network changes.
LEGACY_BASE_URL = "https://aihubmix.com/v1"
LEGACY_MODEL = "deepseek-v4.1-flash-1017"

FAKE_PROVIDERS = frozenset({"fake", "deterministic", "fake_tool"})


@dataclass(frozen=True)
class ProviderPreset:
    name: str
    label: str
    base_url: str
    default_model: str
    api_key_env: str
    models: tuple[str, ...]
    note: str = ""
    # Sent on every request; empty for relays that reject unknown switches.
    extra_body: dict[str, bool] = field(default_factory=dict)

    @property
    def hosts(self) -> tuple[str, ...]:
        host = self.base_url.split("://", 1)[-1].split("/", 1)[0]
        return (host,)


PRESETS: dict[str, ProviderPreset] = {
    "bailian": ProviderPreset(
        name="bailian",
        label="阿里云百炼",
        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
        default_model="deepseek-v4.1-flash",
        api_key_env="DASHSCOPE_API_KEY",
        models=(
            "deepseek-v4.1-flash",
            "deepseek-v4-pro",
            "qwen4-max",
            "qwen3.8-max",
            "kimi-k3",
            "glm-5.2",
        ),
        note="人民币按 token 计费，每个模型有 100 万 token 免费额度（90 天，北京地域）。",
        # Verified 2026-12-04: thinking on turned "pong" into 6039 completion
        # tokens; off costs 3. Every benchmark cell pays this difference.
        extra_body={"enable_thinking": False},
    ),
    "modelscope": ProviderPreset(
        name="modelscope",
        label="魔搭 ModelScope",
        base_url="https://api-inference.modelscope.cn/v1",
        # ModelScope ids are "org/Model", not DashScope's flat ids.
        default_model="Qwen/Qwen3.8-Flash-Next",
        api_key_env="MODELSCOPE_API_KEY",
        models=("Qwen/Qwen3.8-Flash-Next", "Qwen/Qwen3.5-397B-A17B"),
        note=(
            "免费但非商业、无 SLA、按魔粒计量、模型会上下架；只用于冒烟，不进证据。"
            "2026-12-04 实测 DeepSeek-V4.1-Flash 在列表里但返回 no provider supported。"
        ),
        extra_body={"enable_thinking": False},
    ),
    "aihubmix": ProviderPreset(
        name="aihubmix",
        label="AiHubMix",
        base_url=LEGACY_BASE_URL,
        default_model=LEGACY_MODEL,
        api_key_env="AIHUBMIX_API_KEY",
        models=("deepseek-v4.1-flash-1017", "claude-sonnet-5-5", "qwen4-max", "glm-5.4"),
        note="项目此前的默认转售渠道；支持支付宝，充值不收手续费。",
    ),
    "deepseek": ProviderPreset(
        name="deepseek",
        label="DeepSeek 官方",
        base_url="https://api.deepseek.com",
        default_model="deepseek-flash",
        api_key_env="DEEPSEEK_API_KEY",
        models=("deepseek-flash", "deepseek-v4-pro"),
        note="官方只有两个在售模型；模型 id 是 deepseek-flash，不是 deepseek-v4.1-flash。",
    ),
}


def provider_names() -> tuple[str, ...]:
    return tuple(sorted(PRESETS))


def is_preset(name: str) -> bool:
    return name in PRESETS


def get_preset(name: str) -> ProviderPreset:
    try:
        return PRESETS[name]
    except KeyError as exc:
        raise ValueError(
            f"unknown llm provider {name!r}; choose one of {', '.join(provider_names())}"
        ) from exc


def provider_for_base_url(base_url: str) -> str | None:
    """Best-effort label for reporting; never used to build a request."""
    host = base_url.split("://", 1)[-1].split("/", 1)[0].lower()
    for preset in PRESETS.values():
        if host in preset.hosts:
            return preset.name
    return None


@dataclass(frozen=True)
class ResolvedEndpoint:
    provider: str
    base_url: str
    model: str
    api_key_env: str
    known_models: tuple[str, ...]
    extra_body: dict[str, bool] = field(default_factory=dict)


def resolve_endpoint(
    provider: str | None = None,
    *,
    base_url: str | None = None,
    model: str | None = None,
) -> ResolvedEndpoint:
    """Fill the blanks from a preset, keeping any explicit value.

    Explicit arguments win over the preset, in this order:
    `provider` -> preset; `base_url`/`model` -> preset defaults.
    The caller decides whether values also came from the environment.
    """
    name = provider or DEFAULT_BENCHMARK_PROVIDER
    if name in FAKE_PROVIDERS:
        raise ValueError(
            f"provider {name!r} cannot call a real endpoint; choose one of "
            f"{', '.join(provider_names())}"
        )
    preset = get_preset(name)
    return ResolvedEndpoint(
        provider=preset.name,
        base_url=base_url or preset.base_url,
        model=model or preset.default_model,
        api_key_env=preset.api_key_env,
        known_models=preset.models,
        extra_body=dict(preset.extra_body),
    )
