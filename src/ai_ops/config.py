"""Application configuration loaded from environment variables."""

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Validated runtime settings.

    Environment variables use the ``AI_OPS_`` prefix. A local default database
    URL keeps development commands concise; deployments should always override
    it explicitly.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="AI_OPS_",
        extra="ignore",
    )

    environment: Literal["local", "test", "staging", "production"] = "local"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    database_url: str = Field(
        default="postgresql+asyncpg://postgres:postgres@localhost:55432/ai_ops",
        min_length=1,
    )


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide validated configuration."""

    return Settings()
