from types import MappingProxyType

from ai_ops.domain.runs import RunState, RunStatus

TERMINAL_STATES = frozenset({RunState.RESOLVED, RunState.ESCALATED, RunState.FAILED})

_NORMAL_TRANSITIONS = {
    RunState.NEW: {RunState.TRIAGE},
    RunState.TRIAGE: {RunState.GATHER_CONTEXT},
    RunState.GATHER_CONTEXT: {RunState.PLAN},
    RunState.PLAN: {RunState.ACTION_SELECTED, RunState.AWAITING_APPROVAL},
    RunState.AWAITING_APPROVAL: {RunState.ACTION_SELECTED},
    RunState.ACTION_SELECTED: {RunState.EXECUTING},
    RunState.EXECUTING: {RunState.VERIFY},
    RunState.VERIFY: {RunState.GATHER_CONTEXT, RunState.RESOLVED},
}

ALLOWED_TRANSITIONS = MappingProxyType(
    {
        state: frozenset(
            _NORMAL_TRANSITIONS.get(state, set())
            | {RunState.ESCALATED, RunState.FAILED}
        )
        if state not in TERMINAL_STATES
        else frozenset()
        for state in RunState
    }
)


class IllegalTransitionError(ValueError):
    pass


def validate_transition(before: RunState, after: RunState) -> None:
    if after not in ALLOWED_TRANSITIONS[before]:
        raise IllegalTransitionError(f"Illegal run transition: {before} -> {after}")


def status_for(state: RunState) -> RunStatus:
    return {
        RunState.RESOLVED: RunStatus.SUCCEEDED,
        RunState.ESCALATED: RunStatus.ESCALATED,
        RunState.FAILED: RunStatus.FAILED,
    }.get(state, RunStatus.ACTIVE)
