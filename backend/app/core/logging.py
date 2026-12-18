"""Structured JSON logging with secret redaction."""

import json
import logging
import re
import sys
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

_URL_SECRET_RE = re.compile(r"(://[^:/\s]+:)([^@/\s]+)(@)")
_KV_SECRET_RE = re.compile(
    r"(?i)\b(password|passwd|secret|token|api_key|apikey|authorization|jwttoken|refreshtoken"
    r"|feedtoken|x-privatekey|totp|clientcode|pin)\b([\"']?\s*[:=]\s*[\"']?)(?:Bearer\s+)?"
    r"([^\s,;\"']+)"
)
_BEARER_RE = re.compile(r"(?i)\b(Bearer\s+)([A-Za-z0-9._~+/=-]+)")
_SENSITIVE_EXTRA_KEYS = frozenset(
    {
        "password",
        "passwd",
        "secret",
        "token",
        "api_key",
        "apikey",
        "database_url",
        "dsn",
        "authorization",
        "credentials",
        "jwttoken",
        "refreshtoken",
        "feedtoken",
        "x-privatekey",
        "totp",
        "clientcode",
        "pin",
    }
)

_STANDARD_RECORD_ATTRS = frozenset(
    {
        "args",
        "asctime",
        "created",
        "exc_info",
        "exc_text",
        "filename",
        "funcName",
        "levelname",
        "levelno",
        "lineno",
        "module",
        "msecs",
        "message",
        "msg",
        "name",
        "pathname",
        "process",
        "processName",
        "relativeCreated",
        "stack_info",
        "thread",
        "threadName",
        "taskName",
    }
)


def redact_secrets(text: str) -> str:
    """Redact credentials embedded in URLs or key=value pairs."""
    masked = _URL_SECRET_RE.sub(r"\1***\3", text)
    masked = _BEARER_RE.sub(r"\1***", masked)
    return _KV_SECRET_RE.sub(r"\1\2***", masked)


def _sanitize_value(key: str, value: Any) -> Any:
    if key.lower() in _SENSITIVE_EXTRA_KEYS:
        return "***"
    if isinstance(value, str):
        return redact_secrets(value)
    if isinstance(value, dict):
        return {str(k): _sanitize_value(str(k), v) for k, v in value.items()}
    if isinstance(value, list):
        return [_sanitize_value(key, item) for item in value]
    return value


def _sanitize_args(args: Any) -> Any:
    """Mask mapping arguments (or mappings inside tuple arguments) by key name."""
    if isinstance(args, Mapping):
        return {k: _sanitize_value(str(k), v) for k, v in args.items()}
    if isinstance(args, tuple):
        return tuple(
            {k: _sanitize_value(str(k), v) for k, v in a.items()}
            if isinstance(a, Mapping)
            else a
            for a in args
        )
    return args


class SecretMaskingFilter(logging.Filter):
    """Logging filter that redacts credentials from log messages and extra fields."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            if record.args:
                # Mask mapping arguments by key first, then format, then redact the result:
                # redacting the template alone can consume a "%s" placeholder (for example
                # "token=%s") and leave the secret in args.
                record.args = _sanitize_args(record.args)
                try:
                    rendered = record.getMessage()
                except Exception:  # noqa: BLE001 - never let a bad format escape logging
                    rendered = record.msg
                record.msg = redact_secrets(rendered)
                record.args = None
            else:
                record.msg = redact_secrets(record.msg)
        elif not record.args:
            record.msg = redact_secrets(str(record.msg))
        elif record.args:
            if isinstance(record.args, tuple):
                record.args = tuple(
                    redact_secrets(arg) if isinstance(arg, str) else arg for arg in record.args
                )
            elif isinstance(record.args, dict):
                record.args = {
                    k: _sanitize_value(str(k), v) for k, v in record.args.items()
                }
        if record.exc_info and not record.exc_text:
            record.exc_text = logging.Formatter().formatException(record.exc_info)
        if record.exc_text:
            record.exc_text = redact_secrets(record.exc_text)
        for key in list(record.__dict__.keys()):
            if key not in _STANDARD_RECORD_ATTRS:
                record.__dict__[key] = _sanitize_value(key, record.__dict__[key])
        return True


class JsonLogFormatter(logging.Formatter):
    """Emit structured single-line JSON log records with UTC timestamps."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts_utc": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_secrets(record.getMessage()),
        }
        extras = {
            key: _sanitize_value(key, value)
            for key, value in record.__dict__.items()
            if key not in _STANDARD_RECORD_ATTRS and not key.startswith("_")
        }
        if extras:
            payload["context"] = extras
        if record.exc_info:
            payload["exception"] = redact_secrets(self.formatException(record.exc_info))
        return json.dumps(payload, default=str, ensure_ascii=False)


def configure_logging(log_level: str = "INFO", log_format: str = "json") -> None:
    """Configure root and application loggers with secret-masking structured output."""
    root = logging.getLogger()
    root.setLevel(log_level.upper())

    handler = logging.StreamHandler(sys.stdout)
    handler.addFilter(SecretMaskingFilter())
    if log_format == "json":
        handler.setFormatter(JsonLogFormatter())
    else:
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s")
        )

    root.handlers.clear()
    root.addHandler(handler)
