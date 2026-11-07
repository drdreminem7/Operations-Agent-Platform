"""Tests for environment configuration validation."""

import pytest
from pydantic import ValidationError

from ai_ops.config import Settings


def test_database_url_cannot_be_empty() -> None:
    with pytest.raises(ValidationError):
        Settings(database_url="")


def test_environment_must_be_known() -> None:
    with pytest.raises(ValidationError):
        Settings(environment="somewhere")  # type: ignore[arg-type]
