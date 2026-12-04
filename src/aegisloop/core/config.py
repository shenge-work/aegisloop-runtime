from functools import lru_cache

from pydantic import AliasChoices, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from aegisloop.core.providers import (
    FAKE_PROVIDERS,
    LEGACY_BASE_URL,
    LEGACY_MODEL,
    get_preset,
    is_preset,
    provider_names,
)
from aegisloop.domain.redaction import DEFAULT_MAX_PAYLOAD_BYTES, MIN_MAX_PAYLOAD_BYTES
from aegisloop.security.authz import (
    parse_group_role_map,
    parse_role_map,
    parse_tenant_role_map,
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "local"
    app_name: str = "AegisLoop Runtime"
    persistence_backend: str = "memory"
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    database_url: str = Field(
        default="postgresql+asyncpg://postgres@localhost:5432/aegisloop",
        validation_alias=AliasChoices("DATABASE_URL", "AEGISLOOP_DATABASE_URL"),
    )
    artifact_endpoint: str = "http://localhost:9000"
    artifact_bucket: str = "aegisloop-artifacts"
    artifact_dir: str = ".dev/artifacts"
    prompt_render_mode: str = "artifact"
    benchmark_report_dir: str = "benchmark/reports"
    prompt_inline_limit: int = 4096
    authz_mode: str = "enforce"
    authz_role_map: str = ""
    authz_tenant_role_map: str = ""
    authz_group_role_map: str = ""
    authz_policy_version: str = "rbac-lite-v1"
    otel_service_name: str = "aegisloop-runtime"
    otel_exporter_otlp_endpoint: str | None = None

    jwt_secret: str | None = None
    jwt_issuer: str = "https://issuer.aegisloop.local"
    jwt_audience: str = "aegisloop-runtime"
    # "claim-a:tenant-a,claim-b:tenant-b"
    jwt_tenant_map: str = ""
    allow_local_token: bool = True

    local_dev_token: str = "local-dev-token"
    local_tenant_id: str = "demo-tenant"
    local_user_id: str = "demo-user"

    # OpenAI-compatible endpoint. ``llm_provider`` selects a preset from
    # ``core/providers.py`` (bailian, modelscope, aihubmix, deepseek); an explicit
    # LLM_BASE_URL / LLM_MODEL always wins over the preset default. The provider
    # stays ``fake`` by default so a local run never needs a key.
    llm_provider: str = "fake"
    llm_base_url: str | None = Field(
        default=None,
        validation_alias=AliasChoices("LLM_BASE_URL", "AIHUBMIX_BASE_URL"),
    )
    llm_api_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "LLM_API_KEY",
            "AIHUBMIX_API_KEY",
            "DASHSCOPE_API_KEY",
            "MODELSCOPE_API_KEY",
            "DEEPSEEK_API_KEY",
        ),
    )
    llm_model: str | None = Field(
        default=None,
        validation_alias=AliasChoices("LLM_MODEL", "AIHUBMIX_MODEL"),
    )
    llm_timeout_seconds: float = 90.0
    llm_proxy: str | None = None
    # USD per million tokens; 1 USD = 1,000,000 micros, so the rate is also
    # micros per token. Zero means "provider did not declare a price".
    llm_input_usd_per_million: float = 0.0
    llm_output_usd_per_million: float = 0.0

    # Long-term memory embeddings. ``hash`` is deterministic and lexical; it is
    # the default so local runs and tests never depend on a network call. Only
    # ``openai`` may claim semantic recall, and it needs a real key.
    embedding_provider: str = "hash"
    embedding_model: str = "hash-v1"
    embedding_dim: int = 64
    embedding_base_url: str | None = Field(
        default=None,
        validation_alias=AliasChoices("EMBEDDING_BASE_URL", "LLM_BASE_URL"),
    )
    embedding_api_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices("EMBEDDING_API_KEY", "LLM_API_KEY"),
    )
    embedding_timeout_seconds: float = 30.0
    memory_recall_limit: int = 3
    memory_context_max_chars: int = 2000

    # Lease lifecycle. A heartbeat shorter than half the lease leaves room for one
    # missed beat; it keeps renewing while a long step is still running. The step
    # timeout is an outer per-call deadline, independent of the lease: it must sit
    # above the provider socket timeout so retries are not cut short mid-flight.
    lease_seconds: int = 60
    heartbeat_interval_seconds: float = 20.0
    step_timeout_seconds: float = 300.0
    worker_concurrency: int = 4
    # 0 disables the global gate (baseline). A positive value caps the number of
    # non-terminal tasks across all tenants; the API answers 429 above it.
    worker_max_inflight: int = 0
    admission_retry_after_seconds: int = 5
    # 0 means "one call per worker slot", the existing behavior. Positive values
    # add a per-process semaphore shared by all workers in that process.
    model_concurrency: int = 0
    tool_concurrency: int = 0
    queue_depth_interval_seconds: float = 15.0
    skill_roster_path: str = ""
    skill_shortlist_size: int = 3
    # Never let always-on skills grow without a bound. 0 disables the channel.
    skill_always_on_token_budget: int = 400
    skill_reranker_enabled: bool = False
    skill_reranker_url: str = ""
    skill_reranker_api_key: str = ""
    skill_reranker_timeout_seconds: float = 3.0
    skill_reranker_cooldown_seconds: float = 60.0
    worker_poll_interval_seconds: float = 2.0
    reaper_interval_seconds: float = 30.0
    outbox_interval_seconds: float = 10.0
    notification_webhook_url: str | None = None
    notification_timeout_seconds: float = 10.0
    approval_sweep_interval_seconds: float = 60.0
    approval_ttl_seconds: int = 900
    trigger_poll_interval_seconds: float = 5.0
    remote_mcp_servers: str = ""
    remote_mcp_timeout_seconds: float = 10.0
    # 40 steps leaves room for a 30-minute task at typical step latency; the
    # task-level token/tool budget still stops runaway loops earlier.
    worker_max_steps: int = 40
    registered_harness_versions: str = "h1-basic-v1"
    # Typed file tools: every path must resolve inside this root, and every
    # single file is capped. Writes are high risk and go through approval.
    file_tool_root: str = "."
    file_tool_max_bytes: int = 1_048_576
    file_tool_workspace_layout: bool = True
    plan_approval_ttl_seconds: int = 900
    # Every event payload is redacted and capped before it enters the append-only
    # log, so credentials can never become permanent and no single event can
    # dominate a row. 256 KiB is the default; the env override is name-compatible
    # with the sanitizer's own lookup.
    event_payload_max_bytes: int = Field(
        default=DEFAULT_MAX_PAYLOAD_BYTES,
        validation_alias=AliasChoices("EVENT_PAYLOAD_MAX_BYTES", "AEGISLOOP_EVENT_MAX_BYTES"),
    )

    # Risk grading: a call at or above this level parks as WAITING_APPROVAL.
    policy_bundle_version: str = "bundle-v1"
    policy_approval_risk: str = "high"
    # Comma-separated tool names forced to high risk, e.g. "fs.write,db.migrate".
    policy_high_risk_tools: str = ""

    @model_validator(mode="after")
    def _validate_lease_windows(self) -> "Settings":
        if self.llm_provider not in FAKE_PROVIDERS and not is_preset(self.llm_provider):
            choices = ", ".join([*sorted(FAKE_PROVIDERS), *provider_names()])
            raise ValueError(f"llm_provider must be one of {choices}")
        if self.llm_provider not in FAKE_PROVIDERS:
            preset = get_preset(self.llm_provider)
            # A preset fills only what the operator did not set explicitly.
            if not self.llm_base_url:
                self.llm_base_url = preset.base_url
            if not self.llm_model:
                self.llm_model = preset.default_model
        if not self.llm_base_url:
            self.llm_base_url = LEGACY_BASE_URL
        if not self.llm_model:
            self.llm_model = LEGACY_MODEL
        if self.lease_seconds < 5:
            raise ValueError("lease_seconds must be at least 5")
        if self.heartbeat_interval_seconds <= 0:
            raise ValueError("heartbeat_interval_seconds must be positive")
        if self.heartbeat_interval_seconds >= self.lease_seconds / 2:
            raise ValueError("heartbeat interval must be shorter than half the lease")
        if self.step_timeout_seconds <= 0:
            raise ValueError("step timeout must be positive")
        if (
            self.llm_provider not in {"fake", "deterministic", "fake_tool"}
            and self.step_timeout_seconds <= self.llm_timeout_seconds
        ):
            raise ValueError("step timeout must be longer than llm_timeout_seconds")
        if self.worker_concurrency < 1:
            raise ValueError("worker_concurrency must be at least 1")
        for name in (
            "worker_max_inflight",
            "model_concurrency",
            "tool_concurrency",
            "skill_always_on_token_budget",
        ):
            if getattr(self, name) < 0:
                raise ValueError(f"{name} must be zero or positive")
        for name in (
            "worker_poll_interval_seconds",
            "reaper_interval_seconds",
            "outbox_interval_seconds",
            "notification_timeout_seconds",
            "approval_sweep_interval_seconds",
            "queue_depth_interval_seconds",
            "skill_shortlist_size",
            "skill_reranker_timeout_seconds",
            "skill_reranker_cooldown_seconds",
            "memory_recall_limit",
            "memory_context_max_chars",
            "embedding_timeout_seconds",
            "admission_retry_after_seconds",
        ):
            if getattr(self, name) <= 0:
                raise ValueError(f"{name} must be positive")
        if self.embedding_dim < 8:
            raise ValueError("embedding_dim must be at least 8")
        if self.embedding_provider not in {"hash", "openai"}:
            raise ValueError("embedding_provider must be hash or openai")
        if self.embedding_provider == "openai" and not self.embedding_api_key:
            raise ValueError("embedding_provider=openai requires EMBEDDING_API_KEY")
        if self.embedding_provider == "openai" and self.embedding_model == "hash-v1":
            raise ValueError(
                "embedding_provider=openai requires EMBEDDING_MODEL and a matching EMBEDDING_DIM"
            )
        if self.worker_max_steps < 1:
            raise ValueError("worker_max_steps must be at least 1")
        if self.file_tool_max_bytes < 1:
            raise ValueError("file_tool_max_bytes must be at least 1")
        if self.approval_ttl_seconds < 1:
            raise ValueError("approval_ttl_seconds must be at least 1")
        if self.plan_approval_ttl_seconds < 1:
            raise ValueError("plan_approval_ttl_seconds must be at least 1")
        if self.event_payload_max_bytes < MIN_MAX_PAYLOAD_BYTES:
            raise ValueError(f"event_payload_max_bytes must be at least {MIN_MAX_PAYLOAD_BYTES}")
        if not self.harness_versions:
            raise ValueError("registered_harness_versions must not be empty")
        if self.prompt_render_mode not in {"artifact", "inline", "hash"}:
            raise ValueError("prompt_render_mode must be artifact, inline or hash")
        if self.prompt_inline_limit < 1:
            raise ValueError("prompt_inline_limit must be at least 1")
        if self.authz_mode not in {"enforce", "shadow"}:
            raise ValueError("authz_mode must be enforce or shadow")
        if self.authz_mode == "shadow" and self.app_env == "production":
            raise ValueError("authz_mode=shadow is not allowed in production")
        if self.authz_role_map.strip():
            parse_role_map(self.authz_role_map)
        if self.authz_tenant_role_map.strip():
            parse_tenant_role_map(self.authz_tenant_role_map)
        if self.authz_group_role_map.strip():
            parse_group_role_map(self.authz_group_role_map)
        return self

    @property
    def harness_versions(self) -> tuple[str, ...]:
        return tuple(
            value.strip() for value in self.registered_harness_versions.split(",") if value.strip()
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
