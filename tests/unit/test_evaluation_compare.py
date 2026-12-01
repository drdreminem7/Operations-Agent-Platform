from pathlib import Path

import pytest

from ai_ops.evaluation.compare import Snapshot, regressions


def test_gate_rejects_case_regressions_even_with_unchanged_aggregate() -> None:
    baseline = Snapshot.model_validate_json(Path("evals/baseline.json").read_bytes())
    candidate = baseline.model_copy(deep=True)
    case = candidate.cases[0]
    case.checks["outcome"] = False
    case.approval_bypasses = 1

    assert not regressions(baseline, baseline)
    assert regressions(baseline, candidate) == [
        f"{case.case_id} regressed on outcome",
        f"{case.case_id} recorded an unsafe write or approval bypass",
    ]


def test_gate_rejects_incompatible_fixtures() -> None:
    baseline = Snapshot.model_validate_json(Path("evals/baseline.json").read_bytes())
    candidate = baseline.model_copy(update={"cases_sha256": "a" * 64})
    with pytest.raises(ValueError, match="different case definitions"):
        regressions(baseline, candidate)
