"""Runtime configuration. All secrets come from the environment / secret manager; none are defaulted."""
from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="AAKSHARA_", env_file=".env", extra="ignore")

    env: Literal["development", "test", "staging", "production"] = "development"
    # Runtime role: must be a non-owner role WITHOUT BYPASSRLS (SEC-01).
    database_url: str = "postgresql+psycopg://aakshara_app:aakshara_app@localhost:5432/aakshara"
    # Owner role: used only by Alembic migrations and seed scripts.
    database_owner_url: str = "postgresql+psycopg://aakshara_owner:aakshara_owner@localhost:5432/aakshara"
    redis_url: str = "redis://localhost:6379/0"
    # Per-process pool. Size so that (api workers x (pool+overflow)) + workers stays below Postgres max_connections.
    db_pool_size: int = 5
    db_max_overflow: int = 10
    db_pool_timeout_s: int = 10  # fail fast with 503 instead of queueing requests for 30 s
    secret_key: str = Field(default="dev-only-change-me-0123456789abcdef", min_length=32)
    session_ttl_minutes: int = 480
    privileged_session_ttl_minutes: int = 60
    cookie_name: str = "aak_session"
    cors_origins: list[str] = ["http://localhost:3000"]
    public_base_url: str = "http://localhost:3000"
    api_base_url: str = "http://localhost:8000"
    https_only: bool = False  # SEC-08: forced true in staging/production
    trusted_hosts: list[str] = ["*"]

    storage_backend: Literal["local", "s3"] = "local"
    storage_local_dir: str = "/tmp/aakshara-storage"  # noqa: S108  # nosec B108 - dev default; containers use /var/lib/aakshara/storage
    s3_endpoint_url: str | None = None
    s3_bucket: str = "aakshara-private"
    s3_access_key: str | None = None
    s3_secret_key: str | None = None
    download_link_ttl_seconds: int = 120
    max_upload_bytes: int = 10 * 1024 * 1024

    captcha_provider: Literal["sandbox", "turnstile", "hcaptcha"] = "sandbox"
    captcha_secret: str | None = None
    malware_scanner: Literal["sandbox", "clamav"] = "sandbox"
    clamav_host: str = "localhost"
    clamav_port: int = 3310

    rate_limit_backend: Literal["memory", "redis"] = "memory"
    celery_eager: bool = True

    @property
    def is_production_like(self) -> bool:
        return self.env in ("staging", "production")


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    if s.is_production_like:
        # SEC-08 / SEC-10: refuse insecure configuration outside development.
        if not s.https_only:
            raise RuntimeError("AAKSHARA_HTTPS_ONLY must be true in staging/production")
        if s.secret_key.startswith("dev-only"):
            raise RuntimeError("AAKSHARA_SECRET_KEY must be set from the secret manager")
        if s.captcha_provider == "sandbox":
            raise RuntimeError("Sandbox CAPTCHA is not allowed in staging/production")
        if s.malware_scanner == "sandbox":
            raise RuntimeError("Sandbox malware scanner is not allowed in staging/production")
        if any(o == "*" for o in s.cors_origins):
            raise RuntimeError("Wildcard CORS origin is not allowed")
    return s
