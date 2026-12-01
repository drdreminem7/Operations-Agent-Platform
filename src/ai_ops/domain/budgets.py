from datetime import datetime, timedelta
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class RunBudget(BaseModel):
    model_config = ConfigDict(frozen=True, allow_inf_nan=False)

    max_model_calls: int = Field(default=20, ge=1, le=100)
    max_tool_calls: int = Field(default=30, ge=1, le=100)
    max_elapsed_seconds: int = Field(default=3600, ge=1, le=86400)
    max_estimated_cost_usd: float | None = Field(default=None, gt=0)
    input_cost_per_million: float = Field(default=0, ge=0)
    output_cost_per_million: float = Field(default=0, ge=0)
    max_repeated_actions: int = Field(default=3, ge=1, le=10)

    @model_validator(mode="after")
    def valid_pricing(self) -> Self:
        if self.max_estimated_cost_usd is not None and not (
            self.input_cost_per_million or self.output_cost_per_million
        ):
            raise ValueError("An estimated cost limit requires configured token rates")
        return self

    def deadline(self, created_at: datetime) -> datetime:
        return created_at + timedelta(seconds=self.max_elapsed_seconds)
