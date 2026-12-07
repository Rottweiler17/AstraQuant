"""Tests for environment configuration and secret-safe structured JSON logging."""

import io
import json
import logging

import pytest
from pydantic import ValidationError

from backend.app.core.config import Settings
from backend.app.core.logging import JsonLogFormatter, SecretMaskingFilter


def test_settings_enforces_virtual_only_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    """Reject any non-VIRTUAL_ONLY execution mode in configuration."""
    monkeypatch.setenv("ASTRAQUANT_EXECUTION_MODE", "LIVE")
    with pytest.raises(ValidationError):
        Settings()


def test_settings_masks_database_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ensure masked_database_url hides the password."""
    monkeypatch.setenv(
        "ASTRAQUANT_DATABASE_URL",
        "postgresql+psycopg://astra_user:super_secret_pw@db.internal:5432/astraquant",
    )
    settings = Settings()
    masked = settings.masked_database_url()
    assert "super_secret_pw" not in masked
    assert "astra_user:***@db.internal:5432/astraquant" in masked


def test_json_logger_emits_structured_json_and_masks_secrets() -> None:
    """Verify structured JSON formatting and credential redaction in messages & extras."""
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.addFilter(SecretMaskingFilter())
    handler.setFormatter(JsonLogFormatter())

    test_logger = logging.getLogger("astraquant.test.secret")
    test_logger.handlers = [handler]
    test_logger.setLevel(logging.INFO)
    test_logger.propagate = False

    test_logger.info(
        "Connecting to postgresql+psycopg://admin:topsecret99@localhost:5432/db password=rawpass",
        extra={"api_key": "abc-123-secret", "venue": "NSE"},
    )

    output = stream.getvalue().strip()
    parsed = json.loads(output)
    assert parsed["level"] == "INFO"
    assert parsed["logger"] == "astraquant.test.secret"
    assert "ts_utc" in parsed
    assert "topsecret99" not in output
    assert "rawpass" not in output
    assert "abc-123-secret" not in output
    assert parsed["context"]["api_key"] == "***"
    assert parsed["context"]["venue"] == "NSE"
