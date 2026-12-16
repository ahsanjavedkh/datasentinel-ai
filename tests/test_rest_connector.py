"""Unit tests for RestApiConnector using httpx.MockTransport (no network)."""

from __future__ import annotations

import logging

import httpx
import pytest

from datasentinel.config.models import ApiEndpointConfig
from datasentinel.connectors import (
    AuthenticationError,
    HTTPStatusError,
    InvalidResponseError,
    MissingCredentialError,
    PaginationError,
    RestApiConnector,
    RetryExhaustedError,
)
from datasentinel.core.logging import configure_logging

TOKEN = "unit-test-token"
ENV = {"API_TOKEN": TOKEN}


def endpoint(**overrides) -> ApiEndpointConfig:
    data = {
        "name": "api",
        "base_url": "http://api.test",
        "products_path": "/products",
        "items_path": "items",
        "auth": {"type": "bearer", "token_env": "API_TOKEN"},
        "retry": {"max_attempts": 3, "backoff_seconds": 0.5, "max_backoff_seconds": 4},
    }
    data.update(overrides)
    return ApiEndpointConfig.model_validate(data)


class Recorder:
    """Mock transport handler that replays a list of responses/exceptions."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        nxt = self.responses.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return nxt


def ok(items, **extra):
    return httpx.Response(200, json={"items": items, **extra})


def connector(handler, sleeps=None, **overrides) -> RestApiConnector:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    sleep = sleeps.append if sleeps is not None else (lambda s: None)
    return RestApiConnector(endpoint(**overrides), env=ENV, http_client=client, sleep=sleep)


# -- happy paths -------------------------------------------------------------

def test_single_page_with_auth_and_headers():
    rec = Recorder(ok([{"sku": "A"}, {"sku": "B"}]))
    result = connector(rec, headers={"X-Tenant": "eu"}).fetch_products()

    assert [i["sku"] for i in result.items] == ["A", "B"]
    assert (result.pages, result.requests) == (1, 1)
    req = rec.requests[0]
    assert req.headers["Authorization"] == f"Bearer {TOKEN}"
    assert req.headers["X-Tenant"] == "eu"
    assert req.headers["Accept"] == "application/json"
    assert str(req.url) == "http://api.test/products"


def test_root_list_when_items_path_is_none():
    rec = Recorder(httpx.Response(200, json=[{"sku": "A"}]))
    assert connector(rec, items_path=None).fetch_products().items == [{"sku": "A"}]


def test_nested_items_path():
    rec = Recorder(httpx.Response(200, json={"result": {"products": [{"sku": "A"}]}}))
    assert len(connector(rec, items_path="result.products").fetch_products().items) == 1


def test_page_pagination_fetches_until_short_page():
    rec = Recorder(ok([{"n": 1}, {"n": 2}]), ok([{"n": 3}, {"n": 4}]), ok([{"n": 5}]))
    result = connector(rec, pagination={"type": "page", "page_size": 2}).fetch_products()
    assert [i["n"] for i in result.items] == [1, 2, 3, 4, 5]
    assert result.pages == 3
    assert [r.url.params["page"] for r in rec.requests] == ["1", "2", "3"]


def test_offset_pagination():
    rec = Recorder(ok([{"n": 1}, {"n": 2}]), ok([]))
    result = connector(rec, pagination={"type": "offset", "page_size": 2}).fetch_products()
    assert len(result.items) == 2
    assert [r.url.params["offset"] for r in rec.requests] == ["0", "2"]


def test_next_link_pagination():
    rec = Recorder(
        ok([{"n": 1}], links={"next": "http://api.test/products?cursor=b"}),
        ok([{"n": 2}], links={"next": "/products?cursor=c"}),
        ok([{"n": 3}], links={"next": None}),
    )
    result = connector(rec, pagination={"type": "next_link"}).fetch_products()
    assert [i["n"] for i in result.items] == [1, 2, 3]
    assert [r.url.params.get("cursor") for r in rec.requests] == [None, "b", "c"]
    assert all(r.headers["Authorization"] == f"Bearer {TOKEN}" for r in rec.requests)


def test_duplicates_are_returned_unchanged():
    rec = Recorder(ok([{"sku": "A"}, {"sku": "A"}]))
    assert len(connector(rec).fetch_products().items) == 2


# -- retries -----------------------------------------------------------------

def test_retries_5xx_with_exponential_backoff_then_succeeds():
    sleeps: list[float] = []
    rec = Recorder(httpx.Response(503), httpx.Response(502), ok([{"sku": "A"}]))
    result = connector(rec, sleeps).fetch_products()
    assert result.requests == 3
    assert sleeps == [0.5, 1.0]


def test_429_honours_retry_after_capped_by_max_backoff():
    sleeps: list[float] = []
    rec = Recorder(
        httpx.Response(429, headers={"Retry-After": "2"}),
        httpx.Response(429, headers={"Retry-After": "60"}),
        ok([]),
    )
    connector(rec, sleeps).fetch_products()
    assert sleeps == [2.0, 4.0]


def test_timeout_is_retried():
    rec = Recorder(httpx.ReadTimeout("slow"), ok([{"sku": "A"}]))
    assert connector(rec).fetch_products().requests == 2


def test_gives_up_after_max_attempts():
    rec = Recorder(httpx.ConnectError("down"), httpx.ConnectError("down"),
                   httpx.ConnectError("down"))
    with pytest.raises(RetryExhaustedError, match="after 3 attempt"):
        connector(rec).fetch_products()
    assert len(rec.requests) == 3


def test_persistent_timeout_reports_timeout():
    rec = Recorder(*[httpx.ReadTimeout("slow")] * 3)
    with pytest.raises(RetryExhaustedError, match="timeout"):
        connector(rec).fetch_products()


# -- non-retryable errors ----------------------------------------------------

@pytest.mark.parametrize("status", [401, 403])
def test_auth_errors_not_retried(status):
    rec = Recorder(httpx.Response(status))
    with pytest.raises(AuthenticationError) as info:
        connector(rec).fetch_products()
    assert info.value.status_code == status
    assert len(rec.requests) == 1


@pytest.mark.parametrize("status", [400, 404, 422, 301])
def test_client_errors_not_retried(status):
    rec = Recorder(httpx.Response(status, headers={"Location": "http://x"}))
    with pytest.raises(HTTPStatusError):
        connector(rec).fetch_products()
    assert len(rec.requests) == 1


def test_missing_credential_fails_before_any_request():
    with pytest.raises(MissingCredentialError, match="API_TOKEN"):
        RestApiConnector(endpoint(), env={})


# -- response validation -----------------------------------------------------

@pytest.mark.parametrize(
    ("response", "match"),
    [
        (httpx.Response(200, text="<html>oops</html>"), "not JSON"),
        (httpx.Response(200, json={"data": []}), "'items' not found"),
        (httpx.Response(200, json={"items": {"sku": "A"}}), "expected a list"),
        (httpx.Response(200, json={"items": ["A"]}), "not an object"),
    ],
)
def test_invalid_responses(response, match):
    with pytest.raises(InvalidResponseError, match=match):
        connector(Recorder(response)).fetch_products()


# -- pagination safety -------------------------------------------------------

def test_next_link_to_other_host_is_refused():
    rec = Recorder(ok([{"n": 1}], links={"next": "https://evil.test/steal"}))
    with pytest.raises(PaginationError, match="another host"):
        connector(rec, pagination={"type": "next_link"}).fetch_products()
    assert len(rec.requests) == 1  # credentials never sent to evil.test


def test_pagination_loop_detected():
    page = ok([{"n": 1}], links={"next": "/products?cursor=same"})
    rec = Recorder(page, ok([{"n": 2}], links={"next": "/products?cursor=same"}))
    with pytest.raises(PaginationError, match="loop"):
        connector(rec, pagination={"type": "next_link"}).fetch_products()


def test_max_pages_enforced():
    rec = Recorder(*[ok([{"n": i}]) for i in range(5)])
    with pytest.raises(PaginationError, match="max_pages=2"):
        connector(rec, pagination={"type": "page", "page_size": 1, "max_pages": 2}).fetch_products()


# -- secrets -----------------------------------------------------------------

def test_secret_never_in_logs_or_errors(capsys):
    configure_logging("DEBUG")
    rec = Recorder(httpx.Response(503), httpx.Response(503), httpx.Response(503))
    with pytest.raises(RetryExhaustedError) as info:
        connector(rec).fetch_products()
    err = capsys.readouterr().err
    assert "retrying" in err
    assert TOKEN not in err
    assert TOKEN not in str(info.value)
    logging.getLogger("datasentinel").handlers.clear()


def test_error_messages_strip_query_and_userinfo():
    rec = Recorder(httpx.Response(404))
    ep = {"base_url": "http://user:pw@api.test", "products_path": "/products"}
    with pytest.raises(HTTPStatusError) as info:
        connector(rec, **ep).fetch_products()
    assert "pw" not in str(info.value)
    assert "http://api.test/products" in str(info.value)


def test_static_credential_headers_rejected_by_config():
    with pytest.raises(ValueError, match="auth block"):
        endpoint(headers={"Authorization": "Bearer x"})


def test_owned_client_closed_by_context_manager():
    with RestApiConnector(endpoint(), env=ENV) as c:
        client = c._client
    assert client.is_closed
