"""Logging setup with automatic secret redaction.

Every handler installed by configure_logging() passes records through
SecretRedactingFilter, so tokens, API keys and passwords are masked even
if a developer accidentally logs a header dict or a URL with credentials.
"""

from __future__ import annotations

import logging
import re
import sys

REDACTED = "***REDACTED***"

# Key names whose values must never appear in logs.
_SENSITIVE_KEYS = (
    r"authorization|proxy-authorization|x-api-key|api[_-]?key|apikey|"
    r"access[_-]?token|refresh[_-]?token|token|secret|client[_-]?secret|password|passwd"
)

_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # "Authorization: Bearer abc" / "Bearer abc" / "Basic abc"
    (re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9\-._~+/=]+"), rf"\1 {REDACTED}"),
    # key=value, key: value, "key": "value", 'key': 'value'
    (
        re.compile(
            rf"""(?ix)
            (["']?\b(?:{_SENSITIVE_KEYS})["']?\s*[:=]\s*) # key and separator
            (["']?)                                       # optional opening quote
            (?!{re.escape(REDACTED)}|bearer\b|basic\b)    # skip already-redacted values
            [^\s"',&}}]+                                  # the secret value
            """
        ),
        rf"\1\2{REDACTED}",
    ),
    # Credentials embedded in URLs: https://user:pass@host
    (re.compile(r"(?i)(https?://)[^/\s:@]+:[^/\s@]+@"), rf"\1{REDACTED}@"),
)


def redact(text: str) -> str:
    """Return text with any recognisable secrets masked."""
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text


class SecretRedactingFilter(logging.Filter):
    """Logging filter that masks secrets in the fully formatted message."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact(record.getMessage())
        record.args = None
        return True


class RedactingFormatter(logging.Formatter):
    """Formatter that also redacts the final output, including tracebacks."""

    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))


_LOG_FORMAT = "%(asctime)s %(levelname)-8s %(name)s - %(message)s"


def configure_logging(level: str = "INFO") -> None:
    """Configure the 'datasentinel' logger tree. Safe to call more than once."""
    logger = logging.getLogger("datasentinel")
    logger.setLevel(level.upper())
    logger.propagate = False

    for handler in list(logger.handlers):
        logger.removeHandler(handler)

    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(RedactingFormatter(_LOG_FORMAT))
    handler.addFilter(SecretRedactingFilter())
    logger.addHandler(handler)


def get_logger(name: str) -> logging.Logger:
    """Return a child logger under the 'datasentinel' namespace."""
    if not name.startswith("datasentinel"):
        name = f"datasentinel.{name}"
    return logging.getLogger(name)
