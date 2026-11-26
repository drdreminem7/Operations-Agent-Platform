from functools import lru_cache
from typing import Literal

from pydantic import Field, HttpUrl, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="AI_OPS_",
        extra="ignore",
        hide_input_in_errors=True,
    )

    environment: Literal["local", "test", "staging", "production"] = "local"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    database_url: str = Field(
        default="postgresql+asyncpg://postgres:postgres@localhost:55432/ai_ops",
        min_length=1,
    )
    model_provider: Literal["mock", "openai", "ollama"] = "mock"
    model_name: str = Field(default="gpt-6-luna", min_length=1, max_length=100)
    model_reasoning_effort: Literal["none", "low", "medium", "high", "xhigh"] = "low"
    model_timeout_seconds: float = Field(default=30, gt=0, le=60)
    model_max_output_tokens: int = Field(default=2048, ge=256, le=8192)
    openai_api_key: SecretStr | None = None
    ollama_base_url: HttpUrl = HttpUrl("http://127.0.0.1:11434")
    ollama_model: str = Field(default="qwen3:4b", min_length=1, max_length=100)
    allow_low_risk_writes: bool = False

    @model_validator(mode="after")
    def validate_model_configuration(self) -> "Settings":
        if not self.model_name.strip():
            raise ValueError("Model name cannot be blank")
        if not self.ollama_model.strip():
            raise ValueError("Ollama model name cannot be blank")
        if self.model_provider == "openai" and (
            self.openai_api_key is None
            or not self.openai_api_key.get_secret_value().strip()
        ):
            raise ValueError("AI_OPS_OPENAI_API_KEY is required in openai mode")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
