"""End-to-end: the connector, driven by the example YAML, against the Phase 2 mock apps."""

from collections import Counter

import pytest
from fastapi.testclient import TestClient

from datasentinel.config.loader import load_config
from datasentinel.connectors import AuthenticationError, RestApiConnector
from datasentinel.mock_apis.destination_api import create_destination_app
from datasentinel.mock_apis.faults import FaultConfig
from datasentinel.mock_apis.source_api import create_source_app

ENV = {"SOURCE_API_KEY": "e2e-source", "DESTINATION_API_TOKEN": "e2e-dest"}


@pytest.fixture
def config(example_config_path):
    return load_config(example_config_path)


def test_fetch_all_source_products(config):
    client = TestClient(create_source_app(ENV["SOURCE_API_KEY"]))
    result = RestApiConnector(config.source, env=ENV, http_client=client).fetch_products()
    assert len(result.items) == 12
    assert result.pages == 3  # page_size 5 -> 5, 5, 2
    assert len({i["sku"] for i in result.items}) == 12


def test_fetch_all_destination_items_via_next_links(config):
    client = TestClient(create_destination_app(ENV["DESTINATION_API_TOKEN"]))
    result = RestApiConnector(config.destination, env=ENV, http_client=client).fetch_products()
    assert len(result.items) == 13
    assert result.pages == 4  # limit 4 -> 4, 4, 4, 1
    assert Counter(i["product_code"] for i in result.items)["SKU-1011"] == 2


def test_recovers_from_injected_server_errors(config):
    app = create_source_app(ENV["SOURCE_API_KEY"], faults=FaultConfig(fail_first_n=2))
    connector = RestApiConnector(
        config.source, env=ENV, http_client=TestClient(app), sleep=lambda s: None
    )
    result = connector.fetch_products()
    assert len(result.items) == 12
    assert result.requests == 3 + 2  # 3 pages + 2 retries


def test_recovers_from_rate_limiting(config):
    app = create_destination_app(
        ENV["DESTINATION_API_TOKEN"], faults=FaultConfig(fail_first_n=1, fail_status=429)
    )
    sleeps: list[float] = []
    connector = RestApiConnector(
        config.destination, env=ENV, http_client=TestClient(app), sleep=sleeps.append
    )
    assert len(connector.fetch_products().items) == 13
    assert sleeps == [1.0]  # Retry-After from the mock


def test_wrong_credentials_fail_fast(config):
    client = TestClient(create_source_app("the-real-key"))
    with pytest.raises(AuthenticationError):
        RestApiConnector(config.source, env=ENV, http_client=client).fetch_products()
