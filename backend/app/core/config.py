"""Environment-based application configuration using pydantic-settings."""

from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit, urlunsplit

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables or .env file."""

    model_config = SettingsConfigDict(
        env_prefix="ASTRAQUANT_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "AstraQuant"
    app_version: str = "0.1.0"
    environment: Literal["development", "test", "staging", "production"] = "development"
    api_v1_prefix: str = "/api/v1"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    log_format: Literal["json", "text"] = "json"

    # Strictly virtual-only mode enforced across configuration validation
    execution_mode: Literal["VIRTUAL_ONLY"] = "VIRTUAL_ONLY"

    database_url: SecretStr = Field(
        default=SecretStr(
            "postgresql+psycopg://astraquant_dev:change_me_local_only@localhost:5433/astraquant"
        )
    )
    db_echo: bool = False
    db_pool_pre_ping: bool = True
    parquet_root_dir: Path = Path("data/parquet")
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://127.0.0.1:3000"]
    )

    @field_validator("api_v1_prefix")
    @classmethod
    def validate_api_prefix(cls, value: str) -> str:
        """Ensure API prefix starts with a forward slash and has no trailing slash."""
        stripped = value.strip()
        if not stripped.startswith("/"):
            raise ValueError("api_v1_prefix must start with '/'")
        return stripped.rstrip("/") or "/api/v1"

    def masked_database_url(self) -> str:
        """Return database URL with credentials redacted for safe diagnostics."""
        raw = self.database_url.get_secret_value()
        parsed = urlsplit(raw)
        if parsed.password is None and parsed.username is None:
            return raw
        host_port = parsed.hostname or "localhost"
        if parsed.port is not None:
            host_port = f"{host_port}:{parsed.port}"
        user_part = f"{parsed.username}:***@" if parsed.username else "***@"
        return urlunsplit((parsed.scheme, f"{user_part}{host_port}", parsed.path, "", ""))


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
