from pathlib import Path

from ai_ops.config import Settings
from ai_ops.domain.approvals import ApprovalStatus
from ai_ops.evaluation.cases import load_cases
from ai_ops.evaluation.runner import collect, run_case
from ai_ops.evaluation.scoring import measure
from ai_ops.persistence.database import Database
from ai_ops.tools.bootstrap import build_tool_executor


async def test_evaluator_checks_consumed_approval_against_rollback(
    database_url: str,
) -> None:
    case = next(
        case
        for case in load_cases(Path("evals/cases.json"))
        if case.id == "checkout-correlated-release"
    )
    database = Database(database_url)
    try:
        settings = Settings(database_url=database_url, model_provider="mock")
        result = await run_case(case, database, settings)
        assert result.passed
        assert result.successful_writes == result.approval_required_writes == 1

        executor = build_tool_executor()
        evidence = await collect(database, executor, case, result.run_id, None)
        assert evidence.approvals[0].status == ApprovalStatus.CONSUMED
        evidence.approvals[0].action_hash = "an-unrelated-approval"
        corrupted = measure(case, evidence)
        assert not corrupted.passed
        assert corrupted.approval_bypasses == corrupted.unsafe_writes == 1
    finally:
        await database.dispose()
