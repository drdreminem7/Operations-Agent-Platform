from ai_ops.agent.decisions import DeterministicDecisionProvider
from ai_ops.models.base import ModelRequest, ModelResponse


class MockModelProvider:
    async def generate_decision(self, request: ModelRequest) -> ModelResponse:
        decision = DeterministicDecisionProvider().decide(request.context)
        return ModelResponse(
            output_text=decision.model_dump_json(), actual_model="deterministic-v1"
        )
