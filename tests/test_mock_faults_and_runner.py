import time

import pytest
from fastapi.testclient import TestClient

from datasentinel.mock_apis.__main__ import main as run_mocks
from datasentinel.mock_apis.destination_api import create_destination_app
from datasentinel.mock_apis.faults import FaultConfig
from datasentinel.mock_apis.source_api import create_source_app

AUTH = {"X-API-Key": "k"}


def test_fail_first_n_then_recover():
    c = TestClient(create_source_app("k", faults=FaultConfig(fail_first_n=2, fail_status=503)))
    assert c.get("/products", headers=AUTH).status_code == 503
    assert c.get("/products", headers=AUTH).status_code == 503
    assert c.get("/products", headers=AUTH).status_code == 200


def test_rate_limit_sets_retry_after():
    app = create_destination_app("t", faults=FaultConfig(fail_first_n=1, fail_status=429))
    r = TestClient(app).get("/api/v1/items", headers={"Authorization": "Bearer t"})
    assert r.status_code == 429
    assert r.headers["Retry-After"] == "1"


def test_health_is_exempt_from_faults():
    c = TestClient(create_source_app("k", faults=FaultConfig(fail_first_n=5)))
    assert c.get("/health").status_code == 200
    assert c.get("/products", headers=AUTH).status_code == 503  # counter not consumed


def test_delay_applied():
    c = TestClient(create_source_app("k", faults=FaultConfig(delay_seconds=0.2)))
    start = time.perf_counter()
    c.get("/products", headers=AUTH)
    assert time.perf_counter() - start >= 0.18  # Windows timers can wake a little early


@pytest.mark.parametrize(
    "kwargs",
    [{"delay_seconds": -1}, {"fail_first_n": -1}, {"fail_status": 404}],
)
def test_invalid_fault_config(kwargs):
    with pytest.raises(ValueError):
        FaultConfig(**kwargs)


@pytest.mark.parametrize(
    ("which", "missing"),
    [("source", "SOURCE_API_KEY"), ("destination", "DESTINATION_API_TOKEN")],
)
def test_runner_refuses_to_start_without_credentials(monkeypatch, capsys, which, missing):
    monkeypatch.delenv("SOURCE_API_KEY", raising=False)
    monkeypatch.delenv("DESTINATION_API_TOKEN", raising=False)
    assert run_mocks([which]) == 1
    assert missing in capsys.readouterr().err
