from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from ai_ops.api.schemas.incidents import IncidentCreate, IncidentUpdate
from ai_ops.domain.incidents import IncidentSeverity


def test_create_trims_text_and_preserves_timezone() -> None:
    incident = IncidentCreate(
        title="  Checkout latency  ",
        service=" checkout-api ",
        description="  Requests are slow  ",
        severity=IncidentSeverity.SEV2,
        started_at=datetime(2026, 11, 12, tzinfo=UTC),
    )
    assert incident.title == "Checkout latency"
    assert incident.service == "checkout-api"
    assert incident.started_at.tzinfo is not None


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"title": None},
        {"status": None},
        {"title": "  "},
        {"unknown": "value"},
        {"severity": "SEV9"},
        {"started_at": "2026-11-12T10:00:00"},
    ],
)
def test_update_rejects_invalid_payloads(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        IncidentUpdate.model_validate(payload)


def test_update_only_changes_supplied_fields() -> None:
    update = IncidentUpdate.model_validate({"status": "INVESTIGATING"})
    assert update.model_dump(exclude_unset=True) == {"status": "INVESTIGATING"}
