"""Application configuration loaded from environment variables."""

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for the BriefReady backend."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "BriefReady API"
    app_version: str = "0.1.0"
    frontend_origin: str = "http://localhost:3000,http://127.0.0.1:3000"
    database_url: str = "postgresql+asyncpg://briefready:briefready@localhost:5433/briefready"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_fallback_model: str = "gemini-3.1-flash-lite"
    nli_model_path: str = "./models/nli-deberta-v3-small-onnx"
    enable_nli: bool = True
    llm_mode: Literal["live", "replay", "off"] = "off"
    rate_limit_per_minute: int = 120
    max_request_bytes: int = 65536
    project_token_ttl_days: int = 30

    def cors_origins(self) -> list[str]:
        """Parse comma-separated CORS allowlist."""
        return [origin.strip() for origin in self.frontend_origin.split(",") if origin.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
