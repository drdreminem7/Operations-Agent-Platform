from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ai_ops.models.base import ModelCallResult
from ai_ops.persistence.models import ModelCall, RunStep


class ModelCallRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def record(
        self, result: ModelCallResult, run_id: UUID, step_id: UUID
    ) -> None:
        response = result.response_json.copy()
        text = response.get("output_text")
        if isinstance(text, str) and len(text) > 16000:
            response["output_text"] = text[:16000]
            response["output_truncated"] = True
        self.session.add(
            ModelCall(
                id=result.id,
                run_id=run_id,
                step_id=step_id,
                attempt=result.attempt,
                route=result.route,
                estimated_cost_usd=result.estimated_cost_usd,
                provider=result.provider,
                model_name=result.model_name,
                status="FAILED" if result.error else "SUCCEEDED",
                request_json=result.request_json,
                response_json=response,
                decision_json=result.decision.model_dump(mode="json")
                if result.decision
                else None,
                error_json=result.error.model_dump(mode="json")
                if result.error
                else None,
                input_tokens=result.usage.input_tokens,
                output_tokens=result.usage.output_tokens,
                cached_input_tokens=result.usage.cached_input_tokens,
                reasoning_tokens=result.usage.reasoning_tokens,
                latency_ms=result.latency_ms,
            )
        )
        await self.session.flush()

    async def list(self, run_id: UUID) -> list[ModelCall]:
        return list(
            await self.session.scalars(
                select(ModelCall)
                .join(RunStep, RunStep.id == ModelCall.step_id)
                .where(ModelCall.run_id == run_id)
                .order_by(RunStep.sequence_number, ModelCall.attempt)
            )
        )
