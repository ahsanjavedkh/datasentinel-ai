"""Connection set-up from the dashboard: test an API, discover its fields, map, preview, save.

Everything here reuses the deterministic engine (connector, mapper, comparison). The
browser sends "drafts"; this module turns them into the same validated YAML config the
command line uses, so a connection made in the dashboard behaves exactly like one
written by hand.

Secrets: a key typed in the browser is written to the local .env file (and the running
process's environment) under a generated variable NAME. The YAML only holds that name,
and no endpoint ever sends a secret back: the browser only learns whether one is set.
"""

from __future__ import annotations

import os
import re
import time
from collections.abc import Callable, Mapping, MutableMapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import yaml
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError, field_validator

from datasentinel.comparison import ComparisonEngine
from datasentinel.config.loader import load_config
from datasentinel.config.models import (
    ApiEndpointConfig,
    AuthConfig,
    AuthType,
    CanonicalType,
    ComparisonConfig,
    DataSentinelConfig,
    FieldSpec,
    InvestigationConfig,
    KeySpec,
    MappingConfig,
    PaginationConfig,
    ProjectConfig,
    RawType,
    RuleConfig,
    RulesConfig,
    SideMapping,
    VariantMapping,
)
from datasentinel.connectors import ConnectorError, RestApiConnector
from datasentinel.connectors.errors import (
    AuthenticationError,
    HTTPStatusError,
    InvalidResponseError,
    MissingCredentialError,
    RetryExhaustedError,
)
from datasentinel.core.enums import DiscrepancyType
from datasentinel.mapping.engine import FieldMapper
from datasentinel.mapping.models import to_jsonable
from datasentinel.mapping.types import json_type_name
from datasentinel.monitor.paths import display_path
from datasentinel.monitor.presets import get_preset
from datasentinel.monitor.service import MonitorService, slugify
from datasentinel.monitor.store import Integration

ClientFactory = Callable[[ApiEndpointConfig], "httpx.Client | None"]


class SetupError(Exception):
    """The draft cannot be turned into a working configuration (shown to the user)."""


# ---------------------------------------------------------------------------
# Drafts sent by the browser
# ---------------------------------------------------------------------------

class _Draft(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _one_line(value: SecretStr | None) -> SecretStr | None:
    if value is not None and ("\n" in value.get_secret_value()
                              or "\r" in value.get_secret_value()):
        raise ValueError("must be a single line")
    return value


class AuthDraft(_Draft):
    type: AuthType = AuthType.NONE
    header_name: str | None = Field(default=None, max_length=100)
    # Write-only: typed by the user; empty means "keep what is saved".
    secret: SecretStr | None = None      # API key, token, or password (basic)
    username: SecretStr | None = None    # basic auth user name (e.g. WooCommerce key)
    # Names of the env vars already used by a saved connection (never their values).
    token_env: str | None = None
    username_env: str | None = None
    password_env: str | None = None

    _single_line = field_validator("secret", "username")(_one_line)


class EndpointDraft(_Draft):
    preset: str = "custom"
    name: str = Field(min_length=1, max_length=60)
    base_url: str = Field(min_length=1, max_length=500)
    products_path: str = "/products"
    items_path: str | None = None
    timeout_seconds: float = Field(default=10.0, gt=0, le=300)
    verify_tls: bool = True
    headers: dict[str, str] = Field(default_factory=dict)
    auth: AuthDraft = AuthDraft()
    pagination: PaginationConfig = PaginationConfig()


class SidePath(_Draft):
    path: str = Field(min_length=1, max_length=200)
    raw_type: RawType | None = None
    transforms: list[Any] = Field(default_factory=list)


class KeyDraft(_Draft):
    source: SidePath
    destination: SidePath


class FieldDraft(_Draft):
    name: str = Field(min_length=1, max_length=40)
    type: CanonicalType = CanonicalType.STRING
    source: SidePath
    destination: SidePath


class VariantDraft(_Draft):
    source_path: str = Field(min_length=1)
    destination_path: str = Field(min_length=1)
    match_key: KeyDraft
    fields: list[FieldDraft] = Field(default_factory=list)


class MappingDraft(_Draft):
    match_key: KeyDraft
    fields: list[FieldDraft] = Field(default_factory=list)
    variants: VariantDraft | None = None


class ConnectionDraft(_Draft):
    name: str = Field(min_length=1, max_length=80)
    interval_minutes: float = Field(default=5.0, ge=0.5, le=1440)
    data_types: str = Field(default="Products", max_length=120)
    source: EndpointDraft
    destination: EndpointDraft
    mapping: MappingDraft


# ---------------------------------------------------------------------------
# Draft <-> config
# ---------------------------------------------------------------------------

_DEFAULT_RULES = (
    RuleConfig(name="stock-dropped-to-zero", types=(DiscrepancyType.VALUE_MISMATCH,),
               fields=("stock",), became_zero=True, severity="critical",
               description="Shown as sold out while the source has stock; lost sales."),
    RuleConfig(name="price-off-over-5-percent", fields=("price",), min_pct_diff=5,
               severity="critical",
               description="Customers see a clearly wrong price; revenue loss or complaints."),
    RuleConfig(name="price-small-drift", fields=("price",), max_pct_diff=5, severity="medium",
               description="Small price difference, often rounding or a delayed update."),
    RuleConfig(name="stock-mismatch", types=(DiscrepancyType.VALUE_MISMATCH,),
               fields=("stock",), severity="high",
               description="Stock differs; risk of overselling or of missed sales."),
    RuleConfig(name="wrong-category", types=(DiscrepancyType.VALUE_MISMATCH,),
               fields=("category",), severity="medium",
               description="Listed in the wrong category; customers struggle to find it."),
    RuleConfig(name="brand-text-differs", types=(DiscrepancyType.VALUE_MISMATCH,),
               fields=("brand",), severity="low",
               description="Brand spelling differs; usually cosmetic, but hurts search."),
)


def _env_prefix(stem: str) -> str:
    return "DS_" + re.sub(r"[^A-Z0-9]+", "_", stem.upper()).strip("_")


def _auth_config(draft: AuthDraft, prefix: str) -> AuthConfig:
    """AuthConfig for `draft`, keeping saved env names and generating missing ones."""
    t = draft.type
    if t is AuthType.NONE:
        return AuthConfig()
    if t is AuthType.BASIC:
        return AuthConfig(type=t, username_env=draft.username_env or f"{prefix}_USER",
                          password_env=draft.password_env or f"{prefix}_PASSWORD")
    if t is AuthType.API_KEY and not draft.header_name:
        raise SetupError("API key login needs the header name (for example X-API-Key)")
    return AuthConfig(type=t, header_name=draft.header_name if t is AuthType.API_KEY else None,
                      token_env=draft.token_env or f"{prefix}_TOKEN")


def secret_values(draft: AuthDraft, auth: AuthConfig) -> dict[str, str]:
    """{env name: value} for every secret the user typed in this draft."""
    out: dict[str, str] = {}
    if draft.secret is not None and draft.secret.get_secret_value():
        name = auth.password_env if auth.type is AuthType.BASIC else auth.token_env
        if name:
            out[name] = draft.secret.get_secret_value()
    if (auth.type is AuthType.BASIC and draft.username is not None
            and draft.username.get_secret_value() and auth.username_env):
        out[auth.username_env] = draft.username.get_secret_value()
    return out


def endpoint_config(draft: EndpointDraft, prefix: str) -> ApiEndpointConfig:
    """Validated ApiEndpointConfig for a draft (SetupError with a readable message)."""
    items_path = (draft.items_path or "").strip() or None
    products_path = draft.products_path.strip() or "/"
    if not products_path.startswith("/"):
        products_path = "/" + products_path
    try:
        return ApiEndpointConfig(
            name=draft.name.strip(), base_url=draft.base_url.strip(),
            products_path=products_path, items_path=items_path,
            timeout_seconds=draft.timeout_seconds, verify_tls=draft.verify_tls,
            headers={k.strip(): v for k, v in draft.headers.items() if k.strip()},
            auth=_auth_config(draft.auth, prefix), pagination=draft.pagination,
        )
    except ValidationError as exc:
        raise SetupError(_first_error(exc)) from exc


def endpoint_draft(endpoint: ApiEndpointConfig, preset: str,
                   environ: Mapping[str, str]) -> dict[str, Any]:
    """What the browser may see of a saved endpoint: settings and 'is a key saved'."""
    auth = endpoint.auth
    names = auth.referenced_env_vars()
    return {
        "preset": preset,
        "name": endpoint.name,
        "base_url": str(endpoint.base_url).rstrip("/"),
        "products_path": endpoint.products_path,
        "items_path": endpoint.items_path,
        "timeout_seconds": endpoint.timeout_seconds,
        "verify_tls": endpoint.verify_tls,
        "headers": dict(endpoint.headers),
        "auth": {"type": auth.type.value, "header_name": auth.header_name,
                 "token_env": auth.token_env, "username_env": auth.username_env,
                 "password_env": auth.password_env},
        "secret_saved": bool(names) and all(environ.get(n) for n in names),
        "pagination": endpoint.pagination.model_dump(mode="json"),
    }


def _side_path(path: str, raw_type: RawType | None, transforms: Any) -> dict[str, Any]:
    return {"path": path, "raw_type": raw_type.value if raw_type else None,
            "transforms": list(transforms)}


def _field_spec(name: str, ftype: CanonicalType, side: SidePath) -> FieldSpec:
    transforms = tuple(side.transforms) if ftype is CanonicalType.STRING else ()
    return FieldSpec(path=side.path.strip(), type=ftype, raw_type=side.raw_type,
                     transforms=transforms)


def mapping_config(draft: MappingDraft) -> MappingConfig:
    def side(which: str) -> SideMapping:
        key: SidePath = getattr(draft.match_key, which)
        variants = None
        if draft.variants:
            v = draft.variants
            vkey: SidePath = getattr(v.match_key, which)
            variants = VariantMapping(
                path=getattr(v, f"{which}_path").strip(),
                match_key=KeySpec(path=vkey.path.strip(), transforms=tuple(vkey.transforms)),
                fields={f.name: _field_spec(f.name, f.type, getattr(f, which))
                        for f in v.fields})
        return SideMapping(
            match_key=KeySpec(path=key.path.strip(), transforms=tuple(key.transforms)),
            fields={f.name: _field_spec(f.name, f.type, getattr(f, which))
                    for f in draft.fields},
            variants=variants)

    names = [f.name for f in draft.fields]
    if len(names) != len(set(names)):
        raise SetupError("each compared field needs its own name")
    try:
        return MappingConfig(source=side("source"), destination=side("destination"))
    except ValidationError as exc:
        raise SetupError(_first_error(exc)) from exc


def mapping_draft(mapping: MappingConfig) -> dict[str, Any]:
    src, dst = mapping.source, mapping.destination

    def fields(a: dict[str, FieldSpec], b: dict[str, FieldSpec]) -> list[dict[str, Any]]:
        return [{"name": name, "type": spec.type.value,
                 "source": _side_path(spec.path, spec.raw_type, spec.transforms),
                 "destination": _side_path(b[name].path, b[name].raw_type, b[name].transforms)}
                for name, spec in a.items()]

    out: dict[str, Any] = {
        "match_key": {"source": _side_path(src.match_key.path, None, src.match_key.transforms),
                      "destination": _side_path(dst.match_key.path, None,
                                                dst.match_key.transforms)},
        "fields": fields(src.fields, dst.fields),
        "variants": None,
    }
    if src.variants and dst.variants:
        sv, dv = src.variants, dst.variants
        out["variants"] = {
            "source_path": sv.path, "destination_path": dv.path,
            "match_key": {"source": _side_path(sv.match_key.path, None, sv.match_key.transforms),
                          "destination": _side_path(dv.match_key.path, None,
                                                    dv.match_key.transforms)},
            "fields": fields(sv.fields, dv.fields),
        }
    return out


def _known_fields(mapping: MappingConfig) -> set[str]:
    side = mapping.source
    return {"sku"} | set(side.fields) | (set(side.variants.fields) if side.variants else set())


def _fit_rules(rules: RulesConfig, comparison: ComparisonConfig,
               mapping: MappingConfig) -> tuple[RulesConfig, ComparisonConfig]:
    """Drop rules and comparison settings that refer to fields no longer mapped."""
    known = _known_fields(mapping)
    kept = tuple(r for r in rules.rules if set(r.fields) <= known)
    comparison = comparison.model_copy(update={
        "case_insensitive_fields": tuple(f for f in comparison.case_insensitive_fields
                                         if f in known),
        "ignore_fields": tuple(f for f in comparison.ignore_fields if f in known)})
    return rules.model_copy(update={"rules": kept}), comparison


def build_config(draft: ConnectionDraft, stem: str,
                 previous: DataSentinelConfig | None = None) -> DataSentinelConfig:
    prefix = _env_prefix(stem)
    source = endpoint_config(draft.source, f"{prefix}_SOURCE")
    destination = endpoint_config(draft.destination, f"{prefix}_DESTINATION")
    if source.name == destination.name:
        raise SetupError("give the source and the destination different names")
    mapping = mapping_config(draft.mapping)
    if not mapping.source.fields:
        raise SetupError("map at least one field to compare (for example price or stock)")
    if previous is not None:
        rules, comparison = _fit_rules(previous.rules, previous.comparison, mapping)
        investigation = previous.investigation
    else:
        rules, comparison = _fit_rules(RulesConfig(rules=_DEFAULT_RULES), ComparisonConfig(),
                                       mapping)
        investigation = InvestigationConfig()
    try:
        return DataSentinelConfig(
            project=ProjectConfig(name=slugify(draft.name)), source=source,
            destination=destination, mapping=mapping, comparison=comparison, rules=rules,
            investigation=investigation)
    except ValidationError as exc:
        raise SetupError(_first_error(exc)) from exc


def config_yaml(config: DataSentinelConfig, title: str) -> str:
    data = config.model_dump(mode="json", exclude_none=True)
    header = (f"# DataSentinel connection: {title}\n"
              "# Made in the dashboard (Connections). Safe to edit by hand.\n"
              "# Credentials are NOT here: the auth blocks name variables in .env.\n\n")
    return header + yaml.safe_dump(data, sort_keys=False, allow_unicode=True)


# ---------------------------------------------------------------------------
# Discovery and suggestions
# ---------------------------------------------------------------------------

_MAX_DEPTH = 4


def _example(value: Any) -> Any:
    if isinstance(value, str) and len(value) > 60:
        return value[:57] + "..."
    if isinstance(value, dict | list):
        return None
    return value


def discover(records: list[dict[str, Any]], limit: int = 50) -> dict[str, Any]:
    """Every field path seen in the records, with JSON types, an example and how often."""
    fields: dict[str, dict[str, Any]] = {}
    lists: dict[str, list[dict[str, Any]]] = {}

    def walk(node: dict[str, Any], prefix: str, depth: int) -> None:
        for key, value in node.items():
            path = f"{prefix}{key}"
            info = fields.setdefault(path, {"path": path, "types": set(), "example": None,
                                            "count": 0})
            info["count"] += 1
            info["types"].add(json_type_name(value))
            if info["example"] is None:
                info["example"] = _example(value)
            if isinstance(value, dict) and depth < _MAX_DEPTH:
                walk(value, path + ".", depth + 1)
            elif isinstance(value, list) and value and all(isinstance(v, dict) for v in value):
                lists.setdefault(path, []).extend(value[:5])

    sample = records[:limit]
    for record in sample:
        walk(record, "", 1)
    out_fields = [{**f, "types": sorted(f["types"])} for f in fields.values()]
    out_lists = [{"path": p, "fields": discover(items, limit)["fields"]}
                 for p, items in lists.items()]
    return {"records": len(sample), "fields": out_fields, "lists": out_lists}


_SYNONYMS: dict[str, tuple[str, ...]] = {
    "name": ("name", "title", "product_name", "productname"),
    "price": ("price", "pricing.amount", "price.amount", "sellingmode.price.amount",
              "regular_price", "gross_price", "amount", "price_gross"),
    "currency": ("currency", "pricing.currency", "price.currency",
                 "sellingmode.price.currency", "currency_code"),
    "stock": ("stock", "stock_quantity", "inventory.quantity", "stock.available", "quantity",
              "qty", "inventory_quantity", "available", "stock_level"),
    "brand": ("brand", "manufacturer", "vendor", "producer"),
    "category": ("category", "category_path", "category.name", "product_type",
                 "category_name"),
    "ean": ("ean", "barcode", "gtin", "ean13"),
    "attributes": ("attributes", "options", "attrs"),
}
_TYPES = {"price": CanonicalType.DECIMAL, "stock": CanonicalType.INTEGER,
          "attributes": CanonicalType.OBJECT}
_DEFAULT_TRANSFORMS: dict[str, list[str]] = {"currency": ["upper"]}  # "eur" == "EUR"
_KEYS = ("sku", "product_code", "external.id", "external_id", "item_sku", "code",
         "option_code", "variant_sku", "article_number", "symbol")
_VARIANT_LISTS = ("variants", "options", "variations", "children")
_PRODUCT_FIELDS = ("name", "price", "currency", "stock", "brand", "category", "ean")
_VARIANT_FIELDS = ("price", "stock", "attributes")


def _find(paths: dict[str, list[str]], candidates: tuple[str, ...],
          containers: bool = False) -> str | None:
    """First candidate path present; objects/lists only when `containers` is wanted."""
    lowered = {p.lower(): p for p in paths
               if containers or not set(paths[p]) & {"object", "array"}}
    for c in candidates:                      # exact path first
        if c in lowered:
            return lowered[c]
    for c in candidates:                      # then by last segment, shallowest first
        leaf = c.split(".")[-1]
        hits = sorted((p for p in lowered if p.split(".")[-1] == leaf), key=lambda p: p.count("."))
        if hits:
            return lowered[hits[0]]
    return None


def _raw_type(ftype: CanonicalType, observed: list[str]) -> str | None:
    """Expected JSON type when the API differs from the default (e.g. prices as text)."""
    seen = set(observed) - {"null"}
    if ftype in (CanonicalType.DECIMAL, CanonicalType.INTEGER) and seen == {"string"}:
        return "string"
    return None


def _suggest_side(names: tuple[str, ...], fields: dict[str, list[str]],
                  hints: dict[str, Any]) -> dict[str, dict[str, Any]]:
    out = {}
    for name in names:
        hint = hints.get(name)
        if hint and (not fields or hint["path"] in fields):
            out[name] = {"path": hint["path"], "raw_type": hint.get("raw_type"),
                         "transforms": hint.get("transforms",
                                                 list(_DEFAULT_TRANSFORMS.get(name, [])))}
            continue
        ftype = _TYPES.get(name, CanonicalType.STRING)
        path = (_find(fields, _SYNONYMS[name], containers=ftype is CanonicalType.OBJECT)
                if fields else None)
        if path:
            out[name] = {"path": path,
                         "raw_type": _raw_type(ftype, fields[path]),
                         "transforms": list(_DEFAULT_TRANSFORMS.get(name, []))}
    return out


def _paths(discovery: dict[str, Any] | None) -> dict[str, list[str]]:
    return {f["path"]: f["types"] for f in (discovery or {}).get("fields", [])}


def _key(fields: dict[str, list[str]], hint: str | None) -> str | None:
    if hint and (not fields or hint in fields):
        return hint
    return _find(fields, _KEYS)


def _rows(names: tuple[str, ...], src: dict[str, Any], dst: dict[str, Any]) -> list[dict]:
    return [{"name": n, "type": _TYPES.get(n, CanonicalType.STRING).value,
             "source": src[n], "destination": dst[n]}
            for n in names if n in src and n in dst]


def suggest_mapping(source: dict[str, Any] | None, destination: dict[str, Any] | None,
                    source_preset: str = "custom",
                    destination_preset: str = "custom") -> dict[str, Any]:
    """A starting mapping from discovered fields and preset hints. The user reviews it."""
    sp, dp = get_preset(source_preset), get_preset(destination_preset)
    sf, df = _paths(source), _paths(destination)
    upper = ["strip", "upper"]
    skey = _key(sf, (sp.get("match_key") or {}).get("path"))
    dkey = _key(df, (dp.get("match_key") or {}).get("path"))
    src = _suggest_side(_PRODUCT_FIELDS, sf, sp.get("fields", {}))
    dst = _suggest_side(_PRODUCT_FIELDS, df, dp.get("fields", {}))
    result: dict[str, Any] = {
        "match_key": {"source": {"path": skey or "", "raw_type": None, "transforms": upper},
                      "destination": {"path": dkey or "", "raw_type": None,
                                      "transforms": upper}},
        "fields": _rows(_PRODUCT_FIELDS, src, dst),
        "variants": None,
    }

    def variant_list(disc: dict[str, Any] | None, preset: dict[str, Any]):
        lists = {item["path"]: item for item in (disc or {}).get("lists", [])}
        hint = (preset.get("variants") or {}).get("path")
        if hint and (not disc or hint in lists):
            return hint, lists.get(hint), (preset.get("variants") or {}).get("match_key")
        for name in _VARIANT_LISTS:
            if name in lists:
                return name, lists[name], None
        return None, None, None

    s_path, s_list, s_key = variant_list(source, sp)
    d_path, d_list, d_key = variant_list(destination, dp)
    if s_path and d_path:
        svf, dvf = _paths(s_list), _paths(d_list)
        s_vkey, d_vkey = _key(svf, s_key), _key(dvf, d_key)
        if s_vkey and d_vkey:
            vsrc = _suggest_side(_VARIANT_FIELDS, svf, {})
            vdst = _suggest_side(_VARIANT_FIELDS, dvf, {})
            result["variants"] = {
                "source_path": s_path, "destination_path": d_path,
                "match_key": {"source": {"path": s_vkey, "raw_type": None, "transforms": upper},
                              "destination": {"path": d_vkey, "raw_type": None,
                                              "transforms": upper}},
                "fields": _rows(_VARIANT_FIELDS, vsrc, vdst),
            }
    return result


# ---------------------------------------------------------------------------
# Secrets (.env)
# ---------------------------------------------------------------------------

class SecretStore:
    """Writes secrets to the .env file and the running environment. Never reads them out."""

    def __init__(self, env_file: Path, environ: MutableMapping[str, str] | None = None) -> None:
        self.env_file = env_file
        self.environ = os.environ if environ is None else environ

    def is_set(self, name: str) -> bool:
        return bool(self.environ.get(name))

    @staticmethod
    def _quote(value: str) -> str:
        if re.fullmatch(r"[A-Za-z0-9_./:@+\-=]*", value):
            return value
        if "'" not in value:
            return f"'{value}'"
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'

    def _lines(self) -> list[str]:
        if not self.env_file.is_file():
            return []
        return self.env_file.read_text(encoding="utf-8").splitlines()

    def _write(self, lines: list[str]) -> None:
        self.env_file.parent.mkdir(parents=True, exist_ok=True)
        self.env_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def save(self, values: Mapping[str, str]) -> None:
        if not values:
            return
        lines = self._lines()
        for name, value in values.items():
            entry = f"{name}={self._quote(value)}"
            pattern = re.compile(rf"^\s*(export\s+)?{re.escape(name)}\s*=")
            for i, line in enumerate(lines):
                if pattern.match(line):
                    lines[i] = entry
                    break
            else:
                lines.append(entry)
            self.environ[name] = value
        self._write(lines)

    def remove(self, names: list[str], *, only_generated: bool = True) -> None:
        if only_generated:
            names = [n for n in names if n.startswith("DS_")]  # only ones we generated
        if not names:
            return
        patterns = [re.compile(rf"^\s*(export\s+)?{re.escape(n)}\s*=") for n in names]
        lines = [line for line in self._lines() if not any(p.match(line) for p in patterns)]
        self._write(lines)
        for name in names:
            self.environ.pop(name, None)


# ---------------------------------------------------------------------------
# Talking to the APIs (samples only)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Sample:
    items: list[dict[str, Any]]
    pages: int
    complete: bool          # True when every page was read
    elapsed_ms: int


def _first_error(exc: ValidationError) -> str:
    err = exc.errors()[0]
    where = ".".join(str(p) for p in err.get("loc", ()) if p != "__root__")
    message = str(err.get("msg", "invalid value")).removeprefix("Value error, ")
    return f"{where}: {message}" if where else message


def _hint(exc: ConnectorError) -> str:
    if isinstance(exc, MissingCredentialError):
        return "Enter the key or token for this API."
    if isinstance(exc, AuthenticationError):
        return "The API refused the key. Check it is correct and allowed to read products."
    if isinstance(exc, HTTPStatusError) and exc.status_code == 404:
        return "The address was reached but the products path was not found. Check the path."
    if isinstance(exc, RetryExhaustedError):
        return "Could not get an answer. Check the address, and that the API is running."
    if isinstance(exc, InvalidResponseError):
        return ("The API answered, but not with a product list where expected. "
                "Check 'Where the list is' (look at the raw answer below).")
    return "Check the settings and try again."


class SetupService:
    def __init__(self, service: MonitorService, *, connections_dir: Path, secrets: SecretStore,
                 client_factory: ClientFactory | None = None) -> None:
        self.service = service
        self.connections_dir = connections_dir
        self.secrets = secrets
        self._client_factory = client_factory or (lambda _endpoint: None)

    # -- samples ------------------------------------------------------------
    def _env(self, overrides: Mapping[str, str]) -> dict[str, str]:
        return {**self.secrets.environ, **overrides}

    def fetch_sample(self, draft: EndpointDraft, *, max_pages: int = 3,
                     max_items: int = 300) -> tuple[ApiEndpointConfig, Sample]:
        endpoint = endpoint_config(draft, "DS_PREVIEW")
        env = self._env(secret_values(draft.auth, endpoint.auth))
        started = time.perf_counter()
        items: list[dict[str, Any]] = []
        pages, complete = 0, True
        with RestApiConnector(endpoint, env=env, http_client=self._client_factory(endpoint),
                              sleep=time.sleep) as connector:
            for page in connector.iter_pages():
                items.extend(page)
                pages += 1
                if pages >= max_pages or len(items) >= max_items:
                    complete = False
                    break
        return endpoint, Sample(items, pages, complete,
                                int((time.perf_counter() - started) * 1000))

    def test_endpoint(self, draft: EndpointDraft) -> dict[str, Any]:
        """Read the first pages of one API and describe what came back."""
        try:
            _, sample = self.fetch_sample(draft, max_pages=2, max_items=100)
        except SetupError as exc:
            return {"ok": False, "message": str(exc), "hint": "Fix the setting and try again."}
        except ConnectorError as exc:
            return {"ok": False, "message": str(exc), "hint": _hint(exc),
                    "status_code": exc.status_code}
        if not sample.items:
            return {"ok": True, "warning": "The API answered, but the product list is empty.",
                    "items": 0, "pages": sample.pages, "complete": sample.complete,
                    "elapsed_ms": sample.elapsed_ms, "sample": [], "discovery": discover([])}
        return {"ok": True, "items": len(sample.items), "pages": sample.pages,
                "complete": sample.complete, "elapsed_ms": sample.elapsed_ms,
                "sample": sample.items[:3], "discovery": discover(sample.items)}

    def preview(self, source: EndpointDraft, destination: EndpointDraft,
                mapping: MappingDraft, limit: int = 20) -> dict[str, Any]:
        """Map a sample of both sides and compare the products found on both."""
        config = mapping_config(mapping)
        try:
            src_ep, src = self.fetch_sample(source, max_pages=5, max_items=500)
            dst_ep, dst = self.fetch_sample(destination, max_pages=5, max_items=500)
        except ConnectorError as exc:
            raise SetupError(f"{exc} {_hint(exc)}") from exc
        src_map = FieldMapper(config.source).map_records(src_ep.name, src.items)
        dst_map = FieldMapper(config.destination).map_records(dst_ep.name, dst.items)
        comparison = ComparisonEngine(ComparisonConfig()).compare(src_map, dst_map)
        complete = src.complete and dst.complete
        partial_types = {DiscrepancyType.MISSING_IN_DESTINATION,
                         DiscrepancyType.UNEXPECTED_IN_DESTINATION}
        findings = [d for d in comparison.discrepancies
                    if complete or d.type not in partial_types]

        by_sku_field: dict[tuple[str, str], list[str]] = {}
        for d in findings:
            if d.sku and d.field and not d.variant_sku:
                by_sku_field.setdefault((d.sku, d.field), []).append(d.detail)

        src_products = {p.sku: p for p in src_map.products}
        dst_products = {p.sku: p for p in dst_map.products}
        rows = []
        for sku in sorted(comparison.matched_skus)[:limit]:
            sp, dp = src_products[sku], dst_products[sku]
            cells = {}
            for name in config.source.fields:
                s, d = sp.fields.get(name), dp.fields.get(name)
                problems = by_sku_field.get((sku, name), [])
                cells[name] = {
                    "source": to_jsonable(s.value) if s else None,
                    "destination": to_jsonable(d.value) if d else None,
                    "state": "different" if problems else "same",
                    "detail": problems[0] if problems else None,
                }
            variants = len(sp.variants)
            rows.append({"sku": sku, "fields": cells, "variants": variants,
                         "variant_findings": sum(1 for d in findings
                                                 if d.sku == sku and d.variant_sku)})

        field_health = {}
        for name in config.source.fields:
            for label, result in (("source", src_map), ("destination", dst_map)):
                bad = sum(1 for p in result.products
                          if name in p.fields and not p.fields[name].ok)
                if bad:
                    field_health.setdefault(name, {})[label] = bad
        return {
            "complete": complete,
            "source": {"records": len(src.items), "products": len(src_map.products),
                       "unmappable": len(src_map.unmappable), "complete": src.complete},
            "destination": {"records": len(dst.items), "products": len(dst_map.products),
                            "unmappable": len(dst_map.unmappable),
                            "complete": dst.complete},
            "matched": len(comparison.matched_skus),
            "findings": len(findings),
            "by_type": _count_types(findings),
            "field_problems": field_health,
            "unmappable_examples": [u.reason for u in
                                    (src_map.unmappable + dst_map.unmappable)[:5]],
            "rows": rows,
        }

    # -- saved connections ----------------------------------------------------
    def _managed(self, integration: Integration) -> bool:
        path = Path(integration.config_path).resolve()
        return self.connections_dir.resolve() in path.parents

    def describe(self, integration: Integration) -> dict[str, Any]:
        config = load_config(Path(integration.config_path))
        environ = self.secrets.environ
        mapping = mapping_draft(config.mapping) if config.mapping else None
        return {
            "id": integration.id,
            "name": integration.name,
            "interval_minutes": integration.interval_minutes,
            "data_types": integration.data_types,
            "config_path": display_path(integration.config_path),
            "managed": self._managed(integration),
            "source": endpoint_draft(config.source, integration.source_platform, environ),
            "destination": endpoint_draft(config.destination, integration.destination_platform,
                                          environ),
            "mapping": mapping,
        }

    def _new_path(self, name: str) -> Path:
        self.connections_dir.mkdir(parents=True, exist_ok=True)
        base = slugify(name)
        path, n = self.connections_dir / f"{base}.yaml", 2
        while path.exists():
            path, n = self.connections_dir / f"{base}-{n}.yaml", n + 1
        return path

    def _secrets_for(self, draft: ConnectionDraft, config: DataSentinelConfig) -> dict[str, str]:
        values = {**secret_values(draft.source.auth, config.source.auth),
                  **secret_values(draft.destination.auth, config.destination.auth)}
        missing = [n for side in (config.source, config.destination)
                   for n in side.auth.referenced_env_vars()
                   if n not in values and not self.secrets.is_set(n)]
        if missing:
            raise SetupError("enter the key or token for both APIs before saving")
        return values

    def create(self, draft: ConnectionDraft) -> Integration:
        path = self._new_path(draft.name)
        config = build_config(draft, path.stem)
        values = self._secrets_for(draft, config)
        path.write_text(config_yaml(config, draft.name), encoding="utf-8")
        self.secrets.save(values)
        try:
            integration = self.service.register(
                path, name=draft.name.strip(), interval_minutes=draft.interval_minutes,
                source_platform=draft.source.preset, destination_platform=draft.destination.preset,
                data_types=draft.data_types)
        except Exception:
            path.unlink(missing_ok=True)
            raise
        self.service.trigger_check(integration.id, trigger="manual")
        return integration

    def _target_path(self, integration: Integration, name: str) -> Path:
        if self._managed(integration):
            return Path(integration.config_path)
        return self._new_path(name)  # never overwrite a hand-written file: save beside it

    def _write(self, integration: Integration, config: DataSentinelConfig, path: Path,
               title: str, **changes: Any) -> Integration:
        path.write_text(config_yaml(config, title), encoding="utf-8")
        updated = self.service.store.update_integration(integration.id, config_path=str(path),
                                                        **changes)
        self.service.bus.publish("integration.updated", integration_id=integration.id)
        self.service.trigger_check(integration.id, trigger="manual")
        return updated  # type: ignore[return-value]

    def update(self, integration: Integration, draft: ConnectionDraft) -> Integration:
        previous = load_config(Path(integration.config_path))
        path = self._target_path(integration, draft.name)
        config = build_config(draft, path.stem, previous)
        values = self._secrets_for(draft, config)
        self.secrets.save(values)
        return self._write(integration, config, path, draft.name,
                           name=draft.name.strip(), interval_minutes=draft.interval_minutes,
                           data_types=draft.data_types, source_platform=draft.source.preset,
                           destination_platform=draft.destination.preset)

    # -- severity rules and AI settings of one connection ---------------------
    def rules(self, integration: Integration) -> dict[str, Any]:
        config = load_config(Path(integration.config_path))
        fields = sorted(_known_fields(config.mapping)) if config.mapping else ["sku"]
        return {
            "id": integration.id,
            "managed": self._managed(integration),
            "fields": fields,
            "rules": config.rules.model_dump(mode="json", exclude_none=True),
            "investigation": {"provider": config.investigation.provider,
                              "min_severity": config.investigation.min_severity.value},
        }

    def save_rules(self, integration: Integration, rules: dict[str, Any],
                   investigation: dict[str, Any] | None = None) -> Integration:
        previous = load_config(Path(integration.config_path))
        try:
            new_rules = RulesConfig.model_validate(rules)
            inv = previous.investigation
            if investigation:
                inv = InvestigationConfig.model_validate({**inv.model_dump(), **investigation})
            config = DataSentinelConfig.model_validate(
                {**previous.model_dump(), "rules": new_rules.model_dump(),
                 "investigation": inv.model_dump()})
        except ValidationError as exc:
            raise SetupError(_first_error(exc)) from exc
        path = self._target_path(integration, integration.name)
        return self._write(integration, config, path, integration.name)

    def forget(self, integration: Integration) -> None:
        """After deleting a connection: remove the files and keys the dashboard made for it."""
        if not self._managed(integration):
            return
        path = Path(integration.config_path)
        try:
            config = load_config(path)
            names = [n for side in (config.source, config.destination)
                     for n in side.auth.referenced_env_vars()]
        except Exception:  # noqa: BLE001 - a broken file is still removed
            names = []
        still_used = set()
        for other in self.service.store.list_integrations():
            if other.id != integration.id:
                try:
                    cfg = load_config(Path(other.config_path))
                    still_used |= {n for side in (cfg.source, cfg.destination)
                                   for n in side.auth.referenced_env_vars()}
                except Exception:  # noqa: BLE001, S112
                    continue
        self.secrets.remove([n for n in names if n not in still_used])
        path.unlink(missing_ok=True)


def _count_types(findings: list) -> dict[str, int]:
    counts: dict[str, int] = {}
    for d in findings:
        counts[d.type.value] = counts.get(d.type.value, 0) + 1
    return counts


__all__ = [
    "ConnectionDraft", "EndpointDraft", "MappingDraft", "SecretStore", "SetupError",
    "SetupService", "build_config", "discover", "suggest_mapping",
]
