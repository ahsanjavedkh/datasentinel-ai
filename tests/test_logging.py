import logging

import pytest

from datasentinel.core.logging import REDACTED, configure_logging, get_logger, redact


@pytest.mark.parametrize(
    ("text", "secret"),
    [
        ("Authorization: Bearer eyJhbGciOi.abc.def", "eyJhbGciOi.abc.def"),
        ("headers={'X-API-Key': 'sk-live-123'}", "sk-live-123"),
        ('{"api_key": "abc123"}', "abc123"),
        ("password=hunter2&user=bob", "hunter2"),
        ("client_secret: s3cr3t", "s3cr3t"),
        ("GET https://alice:pa55@api.example.com/products", "pa55"),
        ("auth=Basic dXNlcjpwYXNz", "dXNlcjpwYXNz"),
    ],
)
def test_redact_masks_secrets(text, secret):
    out = redact(text)
    assert secret not in out
    assert REDACTED in out


@pytest.mark.parametrize(
    "text",
    [
        "Fetched 120 products from source_shop",
        "SKU ABC-123 price mismatch: 10.00 != 12.00",
        "env SOURCE_API_KEY: set",  # env var *names* are not secrets
    ],
)
def test_redact_leaves_normal_text_alone(text):
    assert redact(text) == text


def test_configured_logger_redacts_output(capsys):
    configure_logging("DEBUG")
    get_logger("test").info("calling API with headers %s", {"Authorization": "Bearer topsecret"})
    err = capsys.readouterr().err
    assert "topsecret" not in err
    assert REDACTED in err


def test_redacts_exception_tracebacks(capsys):
    configure_logging("INFO")
    try:
        raise RuntimeError("request failed: api_key=leaky")
    except RuntimeError:
        get_logger("test").exception("boom")
    err = capsys.readouterr().err
    assert "leaky" not in err


def test_configure_logging_is_idempotent():
    configure_logging("INFO")
    configure_logging("WARNING")
    root = logging.getLogger("datasentinel")
    assert len(root.handlers) == 1
    assert root.level == logging.WARNING


def test_get_logger_namespaces():
    assert get_logger("connectors").name == "datasentinel.connectors"
    assert get_logger("datasentinel.rules").name == "datasentinel.rules"
