import pytest
from fastapi.testclient import TestClient

from datasentinel.mock_apis.destination_api import create_destination_app

TOKEN = "test-destination-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
def client():
    return TestClient(create_destination_app(TOKEN))


def test_health_needs_no_auth(client):
    assert client.get("/health").json()["service"] == "destination"


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Bearer wrong"},
        {"Authorization": f"Basic {TOKEN}"},
        {"Authorization": TOKEN},
    ],
)
def test_rejects_bad_auth(client, headers):
    r = client.get("/api/v1/items", headers=headers)
    assert r.status_code == 401
    assert r.headers["WWW-Authenticate"] == "Bearer"
    assert TOKEN not in r.text


def test_first_page_has_meta_and_absolute_next_link(client):
    body = client.get("/api/v1/items", headers=AUTH).json()
    assert body["meta"] == {"offset": 0, "limit": 5, "total": 13}
    assert len(body["data"]) == 5
    assert body["links"]["next"].startswith("http://testserver/api/v1/items?")
    assert "offset=5" in body["links"]["next"]


def test_following_next_links_returns_all_items(client):
    url, codes = "/api/v1/items?limit=4", []
    while url:
        body = client.get(url, headers=AUTH).json()
        codes += [i["product_code"] for i in body["data"]]
        url = body["links"]["next"]
    assert len(codes) == 13
    assert codes.count("SKU-1011") == 2  # duplicate is served, not de-duplicated


def test_last_page_has_no_next(client):
    body = client.get("/api/v1/items", params={"offset": 10, "limit": 5}, headers=AUTH).json()
    assert len(body["data"]) == 3
    assert body["links"]["next"] is None


@pytest.mark.parametrize("params", [{"offset": -1}, {"limit": 0}, {"limit": 51}])
def test_invalid_pagination_params(client, params):
    assert client.get("/api/v1/items", params=params, headers=AUTH).status_code == 422


def test_destination_schema_differs_from_source(client):
    item = client.get("/api/v1/items", headers=AUTH).json()["data"][0]
    assert set(item) == {
        "product_code", "title", "pricing", "inventory",
        "manufacturer", "category_path", "options",
    }
    assert isinstance(item["pricing"]["amount"], str)


def test_empty_token_not_allowed():
    with pytest.raises(ValueError):
        create_destination_app("")
