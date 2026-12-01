import asyncio
from time import perf_counter
from uuid import uuid4

from pydantic import ValidationError

from ai_ops.agent.prompts import INSTRUCTIONS, decision_schema, prompt_data
from ai_ops.domain.policy import PolicyDecision, PolicyOutcome, PolicyRule
from ai_ops.domain.runs import AgentContext, AgentDecision, RunState
from ai_ops.models.base import (
    ModelCallResult,
    ModelErrorCode,
    ModelFailure,
    ModelProvider,
    ModelProviderError,
    ModelRequest,
    ModelResponse,
)
from ai_ops.tools.policy import PolicyEngine
from ai_ops.tools.registry import ToolRegistry


def build_request(
    context: AgentContext,
    registry: ToolRegistry,
    model_name: str,
    reasoning_effort: str,
    remaining_steps: int,
    max_output_tokens: int,
    *,
    policy: PolicyEngine | None = None,
) -> ModelRequest:
    policy = policy or PolicyEngine()
    tools = [
        tool
        for tool in registry.definitions()
        if policy.evaluate(tool.metadata).outcome != PolicyOutcome.DENY
    ]
    return ModelRequest(
        context=context,
        current_state=RunState.PLAN,
        remaining_steps=remaining_steps,
        model_name=model_name,
        reasoning_effort=reasoning_effort,
        max_output_tokens=max_output_tokens,
        tools=tools,
        output_schema=decision_schema(tools),
    )


def validate_decision(text: str) -> AgentDecision:
    if len(text) > 16000:
        raise ModelProviderError(
            ModelErrorCode.INVALID_DECISION, "Model decision exceeded its size limit"
        )
    try:
        return AgentDecision.model_validate_json(text)
    except ValidationError as error:
        raise ModelProviderError(
            ModelErrorCode.INVALID_DECISION,
            "Model decision did not match the required schema",
        ) from error


async def generate_decision(
    provider: ModelProvider,
    provider_name: str,
    request: ModelRequest,
    registry: ToolRegistry,
    timeout_seconds: float,
    *,
    policy: PolicyEngine | None = None,
) -> ModelCallResult:
    start = perf_counter()
    response = ModelResponse()
    decision = None
    failure = None
    policy_decision: PolicyDecision | None = None
    try:
        async with asyncio.timeout(timeout_seconds):
            response = await provider.generate_decision(request)
        if response.error is not None:
            failure = response.error
        elif response.output_text is None:
            raise ModelProviderError(
                ModelErrorCode.INVALID_RESPONSE, "Model returned no decision"
            )
        else:
            proposal = validate_decision(response.output_text)
            if proposal.decision_type == "CALL_TOOL":
                assert proposal.tool_name is not None
                assert proposal.tool_arguments is not None
                tool = registry.find(proposal.tool_name)
                if tool is not None:
                    try:
                        tool.validate_input(proposal.tool_arguments)
                    except ValidationError as error:
                        raise ModelProviderError(
                            ModelErrorCode.INVALID_ARGUMENTS,
                            "Model supplied invalid tool arguments",
                        ) from error
                policy_decision = (policy or PolicyEngine()).evaluate(
                    tool.metadata if tool else None,
                    service=request.context.incident.service,
                    arguments=proposal.tool_arguments,
                )
                if policy_decision.outcome == PolicyOutcome.DENY:
                    code = {
                        PolicyRule.UNKNOWN_TOOL: ModelErrorCode.UNKNOWN_TOOL,
                        PolicyRule.SERVICE_SCOPE: ModelErrorCode.INVALID_ARGUMENTS,
                    }.get(policy_decision.rule, ModelErrorCode.PROHIBITED_TOOL)
                    raise ModelProviderError(code, policy_decision.reason)
            decision = proposal
    except ModelProviderError as error:
        failure = ModelFailure(code=error.code, message=error.message)
    except TimeoutError:
        failure = ModelFailure(
            code=ModelErrorCode.TIMEOUT, message="Model decision exceeded its timeout"
        )
    except Exception:
        failure = ModelFailure(
            code=ModelErrorCode.INTERNAL_ERROR, message="Model decision provider failed"
        )
    return ModelCallResult(
        id=uuid4(),
        provider=provider_name,
        model_name=request.model_name,
        request_json={
            "instructions": INSTRUCTIONS,
            "input": prompt_data(request),
            "output_schema": request.output_schema,
            "reasoning_effort": request.reasoning_effort,
            "max_output_tokens": request.max_output_tokens,
        },
        response_json=response.model_dump(mode="json"),
        usage=response.usage,
        latency_ms=round((perf_counter() - start) * 1000, 3),
        decision=decision,
        error=failure,
        policy_decision=policy_decision,
    )
