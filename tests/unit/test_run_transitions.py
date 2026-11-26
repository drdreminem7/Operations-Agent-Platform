import pytest

from ai_ops.agent.transitions import (
    IllegalTransitionError,
    status_for,
    validate_transition,
)
from ai_ops.domain.runs import RunState, RunStatus

EXPECTED = {
    "NEW": {"TRIAGE", "FAILED", "ESCALATED"},
    "TRIAGE": {"GATHER_CONTEXT", "FAILED", "ESCALATED"},
    "GATHER_CONTEXT": {"PLAN", "FAILED", "ESCALATED"},
    "PLAN": {"ACTION_SELECTED", "AWAITING_APPROVAL", "FAILED", "ESCALATED"},
    "AWAITING_APPROVAL": {"ACTION_SELECTED", "FAILED", "ESCALATED"},
    "ACTION_SELECTED": {"EXECUTING", "FAILED", "ESCALATED"},
    "EXECUTING": {"VERIFY", "FAILED", "ESCALATED"},
    "VERIFY": {"GATHER_CONTEXT", "RESOLVED", "FAILED", "ESCALATED"},
    "RESOLVED": set(),
    "FAILED": set(),
    "ESCALATED": set(),
}


@pytest.mark.parametrize("before", list(RunState))
@pytest.mark.parametrize("after", list(RunState))
def test_every_legal_and_illegal_transition(before: RunState, after: RunState) -> None:
    if after.value in EXPECTED[before.value]:
        validate_transition(before, after)
    else:
        with pytest.raises(IllegalTransitionError):
            validate_transition(before, after)


@pytest.mark.parametrize("state", list(RunState))
def test_status_matches_state(state: RunState) -> None:
    assert status_for(state) == {
        "RESOLVED": RunStatus.SUCCEEDED,
        "FAILED": RunStatus.FAILED,
        "ESCALATED": RunStatus.ESCALATED,
    }.get(state.value, RunStatus.ACTIVE)
