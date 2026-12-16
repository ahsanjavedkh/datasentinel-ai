import pytest
from fastapi.testclient import TestClient

from datasentinel.mock_apis.source_api import create_source_app

KEY = "test-source-key"
AUTH = {"X-API-Key": KEY}


@pytest.fixture
def client():
    return TestClient(create_source_app(KEY))


def test_health_needs_no_auth(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["service"] == "source"


@pytest.mark.parametrize("headers", [{}, {"X-API-Key": "wrong"}, {"X-API-Key": ""}])
def test_rejects_missing_or_wrong_key(client, headers):
    r = client.get("/products", headers=headers)
    assert r.status_code == 401
    assert r.headers["WWW-Authenticate"] == "ApiKey"
    assert KEY not in r.text


def test_first_page_defaults(client):
    body = client.get("/products", headers=AUTH).json()
    assert body["page"] == 1
    assert body["page_size"] == 5
    assert body["total"] == 12
    assert body["total_pages"] == 3
    assert len(body["items"]) == 5
    assert body["items"][0]["sku"] == "SKU-1001"


def test_walking_all_pages_returns_every_product_once(client):
    skus, page = [], 1
    while True:
        body = client.get("/products", params={"page": page, "page_size": 5}, headers=AUTH).json()
        skus += [p["sku"] for p in body["items"]]
        if page >= body["total_pages"]:
            break
        page += 1
    assert len(skus) == 12 == len(set(skus))


def test_last_page_partial_and_past_end_empty(client):
    assert len(client.get("/products", params={"page": 3}, headers=AUTH).json()["items"]) == 2
    assert client.get("/products", params={"page": 99}, headers=AUTH).json()["items"] == []


@pytest.mark.parametrize("params", [{"page": 0}, {"page_size": 0}, {"page_size": 101}])
def test_invalid_pagination_params(client, params):
    assert client.get("/products", params=params, headers=AUTH).status_code == 422


def test_custom_products_override():
    c = TestClient(create_source_app(KEY, products=[]))
    body = c.get("/products", headers=AUTH).json()
    assert body["items"] == [] and body["total"] == 0


def test_empty_key_not_allowed():
    with pytest.raises(ValueError):
        create_source_app("")


@pytest.mark.parametrize("factory", ["source", "destination"])
def test_root_redirects_to_docs(factory):
    from datasentinel.mock_apis.destination_api import create_destination_app

    app = create_source_app(KEY) if factory == "source" else create_destination_app("t")
    r = TestClient(app).get("/", follow_redirects=False)
    assert r.status_code == 307
    assert r.headers["location"] == "/docs"
