from ai_ops.config import Settings
from ai_ops.models.base import ModelErrorCode, ModelProvider, ModelProviderError
from ai_ops.models.mock import MockModelProvider
from ai_ops.models.ollama import OllamaModelProvider
from ai_ops.models.openai import OpenAIModelProvider
from ai_ops.models.vllm import VLLMProvider


class ModelProviders:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def get(self, name: str) -> ModelProvider:
        if name == "mock":
            return MockModelProvider()
        if name == "ollama":
            return OllamaModelProvider(
                str(self.settings.ollama_base_url), self.settings.model_timeout_seconds
            )
        if name == "vllm":
            return VLLMProvider(
                str(self.settings.vllm_base_url),
                self.settings.vllm_api_key,
                self.settings.model_timeout_seconds,
            )
        if (
            name == "openai"
            and self.settings.openai_api_key is not None
            and self.settings.openai_api_key.get_secret_value().strip()
        ):
            return OpenAIModelProvider(
                self.settings.openai_api_key, self.settings.model_timeout_seconds
            )
        raise ModelProviderError(
            ModelErrorCode.NOT_CONFIGURED, "Requested model provider is not configured"
        )
