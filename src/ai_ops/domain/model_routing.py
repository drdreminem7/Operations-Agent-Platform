from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ProviderName = Literal["mock", "openai", "ollama", "vllm"]
RouteName = Literal["fixed", "fast", "strong", "fallback"]
RoutingMode = Literal["fixed", "adaptive"]


class ModelRates(BaseModel):
    model_config = ConfigDict(frozen=True, allow_inf_nan=False, extra="forbid")

    input_per_million: float = Field(ge=0)
    output_per_million: float = Field(ge=0)

    def estimate(
        self, input_tokens: int | None, output_tokens: int | None
    ) -> float | None:
        if input_tokens is None or output_tokens is None:
            return None
        return (
            input_tokens * self.input_per_million
            + output_tokens * self.output_per_million
        ) / 1_000_000


class ModelTarget(BaseModel):
    model_config = ConfigDict(frozen=True, str_strip_whitespace=True, extra="forbid")

    provider: ProviderName
    model_name: str = Field(min_length=1, max_length=100)
    reasoning_effort: Literal["none", "low", "medium", "high", "xhigh"] = "none"
    rates: ModelRates | None = None


class RoutingRules(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    fast_rates: ModelRates | None = None
    strong: ModelTarget | None = None
    fallback: ModelTarget | None = None
