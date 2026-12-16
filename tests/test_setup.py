"""Phase 9, step 3: adding connections from the dashboard (test, discover, map, preview, save).

The two mock APIs run in-process. Secrets go to a temp .env file and a dict that
stands in for the process environment, so nothing leaks between tests."""

import json
from pathlib import Path

import pytest
import yaml
from dotenv import dotenv_values
from fastapi.testclient import TestClient

from datasentinel.config.loader import load_config
from datasentinel.mock_apis.destination_api import create_destination_app
from datasentinel.mock_apis.source_api import create_source_app
from datasentinel.monitor import MonitorService, Store
from datasentinel.monitor.api import create_app
from datasentinel.monitor.setup import (
    ConnectionDraft,
    EndpointDraft,
    MappingDraft,
    SecretStore,
    SetupError,
    SetupService,
    build_config,
    discover,
    suggest_mapping,
)
from datasentinel.pipeline import run_pipeline

KEY, TOKEN = "src-key-123", "dst-token-456"
EXAMPLE = Path(__file__).parent.parent / "config" / "datasentinel.example.yaml"
DASHBOARD = {"X-DataSentinel": "1"}


def _client(endpoint):
    if str(endpoint.base_url).startswith("http://127.0.0.1:8001"):
        return TestClient(create_source_app(KEY))
    return TestClient(create_destination_app(TOKEN))


def shop(secret: str | None = KEY, **changes) -> dict:
    draft = {"preset": "demo_shop", "name": "source_shop", "base_url": "http://127.0.0.1:8001",
             "products_path": "/products", "items_path": "items",
             "auth": {"type": "api_key", "header_name": "X-API-Key", "secret": secret},
             "pagination": {"type": "page", "page_param": "page",
                            "page_size_param": "page_size", "page_size": 5}}
    return {**draft, **changes}


def marketplace(secret: str | None = TOKEN) -> dict:
    return {"preset": "demo_marketplace", "name": "marketplace",
            "base_url": "http://127.0.0.1:8002", "products_path": "/api/v1/items",
            "items_path": "data", "auth": {"type": "bearer", "secret": secret},
            "pagination": {"type": "next_link", "page_size_param": "limit", "page_size": 4,
                           "next_link_path": "links.next"}}


@pytest.fixture
def environ():
    return {}


@pytest.fixture
def setup(tmp_path, environ):
    def pipeline(config):
        return run_pipeline(config, env=environ, source_client=_client(config.source),
                            destination_client=_client(config.destination))

    service = MonitorService(Store(":memory:"), pipeline=pipeline)
    yield SetupService(service, connections_dir=tmp_path / "config" / "connections",
                       secrets=SecretStore(tmp_path / ".env", environ), client_factory=_client)
    service.shutdown()


@pytest.fixture
def api(setup):
    return TestClient(create_app(setup.service, setup=setup), headers=DASHBOARD)


def _suggested(setup) -> dict:
    src = setup.test_endpoint(EndpointDraft.model_validate(shop()))
    dst = setup.test_endpoint(EndpointDraft.model_validate(marketplace()))
    return suggest_mapping(src["discovery"], dst["discovery"], "demo_shop", "demo_marketplace")


def _draft(setup, **changes) -> dict:
    return {"name": "Demo shop → Demo marketplace", "interval_minutes": 5,
            "source": shop(), "destination": marketplace(), "mapping": _suggested(setup),
            **changes}


# --- discovery and suggestions ------------------------------------------------

def test_discover_lists_nested_paths_types_and_variant_lists():
    found = discover([
        {"sku": "A", "pricing": {"amount": "1.50"}, "tags": ["x"],
         "options": [{"code": "A-1", "stock": 2}]},
        {"sku": "B", "pricing": {"amount": None}},
    ])
    fields = {f["path"]: f for f in found["fields"]}
    assert fields["pricing.amount"]["types"] == ["null", "string"]
    assert fields["pricing.amount"]["example"] == "1.50"
    assert fields["sku"]["count"] == 2 and fields["tags"]["types"] == ["array"]
    assert [lst["path"] for lst in found["lists"]] == ["options"]
    assert {f["path"] for f in found["lists"][0]["fields"]} == {"code", "stock"}


def test_suggestion_for_the_demo_apis_matches_the_hand_written_config(setup):
    suggestion = _suggested(setup)
    example = load_config(EXAMPLE).mapping
    built = build_config(ConnectionDraft.model_validate(
        {"name": "x", "source": shop(), "destination": marketplace(), "mapping": suggestion}),
        "x").mapping
    assert built.source.fields == example.source.fields
    assert built.destination.fields == example.destination.fields
    assert built.source.variants == example.source.variants
    assert built.destination.variants == example.destination.variants


def test_suggestion_without_presets_uses_field_names_and_spots_prices_sent_as_text():
    src = discover([{"sku": "A", "title": "Mug", "price": 9.5, "stock_quantity": 3}])
    dst = discover([{"external": {"id": "A"}, "name": "Mug",
                     "sellingMode": {"price": {"amount": "9.50", "currency": "PLN"}},
                     "stock": {"available": 3}}])
    s = suggest_mapping(src, dst)
    assert s["match_key"]["source"]["path"] == "sku"
    assert s["match_key"]["destination"]["path"] == "external.id"
    rows = {r["name"]: r for r in s["fields"]}
    assert set(rows) == {"name", "price", "stock"}           # currency only on one side
    assert rows["name"]["source"]["path"] == "title"
    assert rows["price"]["destination"] == {"path": "sellingMode.price.amount",
                                            "raw_type": "string", "transforms": []}
    assert rows["stock"]["destination"]["path"] == "stock.available"
    assert rows["price"]["type"] == "decimal" and rows["stock"]["type"] == "integer"


# --- testing a connection --------------------------------------------------------

def test_test_endpoint_reads_a_sample_and_never_echoes_the_key(setup):
    result = setup.test_endpoint(EndpointDraft.model_validate(shop()))
    assert result["ok"] is True and result["items"] == 10 and result["pages"] == 2
    assert result["complete"] is False                      # stopped after 2 pages
    assert len(result["sample"]) == 3
    assert KEY not in json.dumps(result)
    assert setup.secrets.environ == {}                      # a test saves nothing


@pytest.mark.parametrize(("secret", "hint"), [
    ("wrong", "refused the key"),
    (None, "Enter the key"),
])
def test_test_endpoint_explains_failures(setup, secret, hint):
    result = setup.test_endpoint(EndpointDraft.model_validate(shop(secret=secret)))
    assert result["ok"] is False and hint in result["hint"]
    assert "wrong" not in result["message"]


def test_test_endpoint_reports_a_wrong_list_location(setup):
    result = setup.test_endpoint(EndpointDraft.model_validate(shop(items_path="products")))
    assert result["ok"] is False and "'products' not found" in result["message"]
    assert "Where the list is" in result["hint"]


# --- preview ---------------------------------------------------------------------

def test_preview_compares_the_sample_with_the_real_engine(setup):
    mapping = MappingDraft.model_validate(_suggested(setup))
    result = setup.preview(EndpointDraft.model_validate(shop()),
                           EndpointDraft.model_validate(marketplace()), mapping)
    assert result["complete"] is True and result["matched"] > 0
    rows = {r["sku"]: r for r in result["rows"]}
    price = rows["SKU-1002"]["fields"]["price"]
    assert price["state"] == "different" and price["source"] == "89.5"
    assert rows["SKU-1003"]["fields"]["price"]["state"] == "same"
    assert result["findings"] > 0 and result["by_type"]["value_mismatch"] >= 1


def test_preview_reports_field_problems_from_a_bad_mapping(setup):
    mapping = _suggested(setup)
    for row in mapping["fields"]:
        if row["name"] == "price":
            row["destination"]["raw_type"] = None   # marketplace sends text: type mismatch
    result = setup.preview(EndpointDraft.model_validate(shop()),
                           EndpointDraft.model_validate(marketplace()),
                           MappingDraft.model_validate(mapping))
    assert result["field_problems"]["price"]["destination"] > 0


# --- saving connections ----------------------------------------------------------------

def test_create_saves_yaml_and_keys_separately_and_runs_a_check(api, setup, tmp_path, environ):
    response = api.post("/api/connections", json=_draft(setup))
    assert response.status_code == 201, response.text
    created = response.json()
    assert KEY not in response.text and TOKEN not in response.text

    # The browser gets the location inside the project only, never the full path.
    assert created["config_path"] == "config/connections/demo-shop-demo-marketplace.yaml"
    assert tmp_path.as_posix() not in response.text and str(tmp_path) not in response.text
    path = Path(setup.service.store.get_integration(created["id"]).config_path)
    assert path.parent == tmp_path / "config" / "connections"
    text = path.read_text(encoding="utf-8")
    assert KEY not in text and TOKEN not in text
    config = load_config(path)
    assert config.source.auth.token_env == "DS_DEMO_SHOP_DEMO_MARKETPLACE_SOURCE_TOKEN"
    stored = dotenv_values(tmp_path / ".env")
    assert stored[config.source.auth.token_env] == KEY
    assert stored[config.destination.auth.token_env] == TOKEN
    assert environ[config.destination.auth.token_env] == TOKEN
    assert {r.name for r in config.rules.rules} >= {"stock-mismatch", "price-small-drift"}

    setup.service.shutdown()                       # wait for the first check
    run = setup.service.store.last_run(created["id"])
    assert run["status"] == "failed" and run["discrepancies"] == 13

    described = api.get(f"/api/connections/{created['id']}").json()
    assert described["managed"] is True
    assert described["source"]["secret_saved"] is True
    assert KEY not in json.dumps(described)
    assert described["mapping"]["match_key"]["source"]["path"] == "sku"


def test_create_refuses_without_keys_and_writes_nothing(api, setup, tmp_path):
    draft = _draft(setup, source=shop(secret=None))
    response = api.post("/api/connections", json=draft)
    assert response.status_code == 422 and "key or token" in response.json()["detail"]
    assert not (tmp_path / ".env").exists()
    assert not list((tmp_path / "config" / "connections").glob("*.yaml"))


def test_update_keeps_saved_keys_and_preserves_rules(api, setup, tmp_path, environ):
    created = api.post("/api/connections", json=_draft(setup)).json()
    described = api.get(f"/api/connections/{created['id']}").json()
    draft = {"name": "Renamed", "interval_minutes": 15,
             "source": {**described["source"], "auth": {**described["source"]["auth"],
                                                        "secret": ""}},
             "destination": {**described["destination"],
                             "auth": {**described["destination"]["auth"]}},
             "mapping": {**described["mapping"],
                         "fields": [f for f in described["mapping"]["fields"]
                                    if f["name"] != "brand"]}}
    for side in ("source", "destination"):
        draft[side].pop("secret_saved")
    response = api.put(f"/api/connections/{created['id']}", json=draft)
    assert response.status_code == 200, response.text
    assert response.json()["name"] == "Renamed"
    assert response.json()["interval_minutes"] == 15
    config = load_config(Path(created["config_path"]))
    assert "brand" not in config.mapping.source.fields
    assert "brand-text-differs" not in {r.name for r in config.rules.rules}   # rule dropped
    assert environ[config.source.auth.token_env] == KEY                     # kept


def test_editing_a_hand_written_config_saves_a_copy(api, setup, tmp_path, environ):
    environ.update({"SOURCE_API_KEY": KEY, "DESTINATION_API_TOKEN": TOKEN})
    integration = setup.service.register(EXAMPLE)
    before = EXAMPLE.read_text(encoding="utf-8")
    described = api.get(f"/api/connections/{integration.id}").json()
    assert described["managed"] is False and described["source"]["secret_saved"] is True
    draft = {k: described[k] for k in ("name", "interval_minutes", "data_types")}
    for side in ("source", "destination"):
        draft[side] = {k: v for k, v in described[side].items() if k != "secret_saved"}
    draft["mapping"] = described["mapping"]
    assert api.put(f"/api/connections/{integration.id}", json=draft).status_code == 200
    assert EXAMPLE.read_text(encoding="utf-8") == before
    moved = setup.service.store.get_integration(integration.id)
    assert Path(moved.config_path).parent == tmp_path / "config" / "connections"
    assert load_config(Path(moved.config_path)).source.auth.token_env == "SOURCE_API_KEY"


def test_delete_removes_the_generated_file_and_keys(api, setup, tmp_path, environ):
    created = api.post("/api/connections", json=_draft(setup)).json()
    setup.service.shutdown()
    assert api.delete(f"/api/integrations/{created['id']}").status_code == 204
    assert not Path(created["config_path"]).exists()
    assert not any(k.startswith("DS_") for k in dotenv_values(tmp_path / ".env"))
    assert environ == {}


def test_build_config_rejects_unusable_drafts(setup):
    mapping = _suggested(setup)
    same_names = {"name": "x", "source": shop(), "destination": {**marketplace(),
                                                                  "name": "source_shop"},
                  "mapping": mapping}
    with pytest.raises(SetupError, match="different names"):
        build_config(ConnectionDraft.model_validate(same_names), "x")
    no_fields = {"name": "x", "source": shop(), "destination": marketplace(),
                 "mapping": {**mapping, "fields": []}}
    with pytest.raises(SetupError, match="at least one field"):
        build_config(ConnectionDraft.model_validate(no_fields), "x")
    no_header = shop()
    no_header["auth"] = {"type": "api_key", "secret": KEY}
    with pytest.raises(SetupError, match="header name"):
        build_config(ConnectionDraft.model_validate(
            {"name": "x", "source": no_header, "destination": marketplace(),
             "mapping": mapping}), "x")


# --- secrets file and request guard --------------------------------------------------

def test_secret_store_round_trips_awkward_values_and_keeps_other_lines(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("# mine\nOTHER=1\nDS_A_TOKEN=old\n", encoding="utf-8")
    environ: dict[str, str] = {}
    store = SecretStore(env_file, environ)
    values = {"DS_A_TOKEN": "new value #1", "DS_B_TOKEN": "it's \"quoted\" \\ ok"}
    store.save(values)
    assert dotenv_values(env_file) == {"OTHER": "1", **values}
    assert env_file.read_text(encoding="utf-8").startswith("# mine\nOTHER=1\n")
    store.remove(["DS_A_TOKEN", "OTHER"])                   # only DS_ names are removed
    assert dotenv_values(env_file) == {"OTHER": "1", "DS_B_TOKEN": values["DS_B_TOKEN"]}


def test_secrets_must_be_one_line():
    with pytest.raises(ValueError, match="single line"):
        EndpointDraft.model_validate(shop(secret="a\nB=c"))


def test_changes_need_the_dashboard_header_and_same_origin(setup):
    client = TestClient(create_app(setup.service, setup=setup))
    assert client.get("/api/setup/presets").status_code == 200
    assert client.post("/api/setup/test", json=shop()).status_code == 403
    foreign = {**DASHBOARD, "Origin": "https://evil.example"}
    assert client.post("/api/setup/test", json=shop(), headers=foreign).status_code == 403
    same = {**DASHBOARD, "Origin": "http://testserver"}
    assert client.post("/api/setup/test", json=shop(), headers=same).json()["ok"] is True


def test_presets_are_listed_with_their_hints(api):
    presets = {p["id"]: p for p in api.get("/api/setup/presets").json()}
    assert {"demo_shop", "demo_marketplace", "woocommerce", "allegro", "custom"} <= set(presets)
    assert presets["allegro"]["headers"]["Accept"].startswith("application/vnd.allegro")
    yaml.safe_dump(presets)  # plain data only
