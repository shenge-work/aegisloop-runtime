from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "local"
    app_name: str = "AegisLoop Runtime"
    persistence_backend: str = "memory"
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    database_url: str = "postgresql+asyncpg://aegisloop:aegisloop@localhost:5432/aegisloop"
    artifact_endpoint: str = "http://localhost:9000"
    artifact_bucket: str = "aegisloop-artifacts"
    otel_service_name: str = "aegisloop-runtime"
    otel_exporter_otlp_endpoint: str | None = None

    local_dev_token: str = "local-dev-token"
    local_tenant_id: str = "demo-tenant"
    local_user_id: str = "demo-user"


@lru_cache
def get_settings() -> Settings:
    return Settings()
