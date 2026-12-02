from functools import lru_cache

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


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


@lru_cache
def get_settings() -> Settings:
    return Settings()
