"""Pydantic models describing a DataSentinel run configuration (YAML).

Auth blocks hold the NAMES of environment variables, never secret values.
Unknown keys are rejected so typos in YAML fail fast instead of silently.
"""

from __future__ import annotations

import re
from decimal import Decimal
from enum import StrEnum
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator, model_validator

from datasentinel.core.enums import DiscrepancyType, Severity
from datasentinel.mapping.transforms import TransformSpec, parse_transform

_ENV_NAME_PATTERN = r"^[A-Z][A-Z0-9_]*$"


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class AuthType(StrEnum):
    NONE = "none"
    API_KEY = "api_key"
    BEARER = "bearer"
    BASIC = "basic"


class AuthConfig(_StrictModel):
    """How to authenticate against one API. Secrets are referenced by env var name."""

    type: AuthType = AuthType.NONE
    header_name: str | None = None
    token_env: str | None = Field(default=None, pattern=_ENV_NAME_PATTERN)
    username_env: str | None = Field(default=None, pattern=_ENV_NAME_PATTERN)
    password_env: str | None = Field(default=None, pattern=_ENV_NAME_PATTERN)

    @model_validator(mode="after")
    def _check_required_fields(self) -> Self:
        required: dict[AuthType, tuple[str, ...]] = {
            AuthType.NONE: (),
            AuthType.API_KEY: ("header_name", "token_env"),
            AuthType.BEARER: ("token_env",),
            AuthType.BASIC: ("username_env", "password_env"),
        }
        missing = [f for f in required[self.type] if getattr(self, f) is None]
        if missing:
            raise ValueError(f"auth type '{self.type.value}' requires: {', '.join(missing)}")
        return self

    def referenced_env_vars(self) -> list[str]:
        """Names of the environment variables this auth block depends on."""
        names = (self.token_env, self.username_env, self.password_env)
        return [n for n in names if n]


class PaginationType(StrEnum):
    NONE = "none"            # one request returns everything
    PAGE = "page"            # ?page=1&page_size=50
    OFFSET = "offset"        # ?offset=0&limit=50
    NEXT_LINK = "next_link"  # follow a URL found in the response body


class PaginationConfig(_StrictModel):
    """How to walk through all pages of a product listing."""

    type: PaginationType = PaginationType.NONE
    page_size: int = Field(default=50, ge=1, le=1000)
    page_param: str = "page"
    start_page: int = Field(default=1, ge=0)
    page_size_param: str = "page_size"  # also sent on the first next_link request
    offset_param: str = "offset"
    limit_param: str = "limit"
    next_link_path: str = "links.next"
    max_pages: int = Field(default=1000, ge=1)  # safety stop against endless paging


class RetryConfig(_StrictModel):
    """Retries for timeouts, connection errors, 429 and 5xx responses."""

    max_attempts: int = Field(default=3, ge=1, le=10)
    backoff_seconds: float = Field(default=0.5, ge=0)
    max_backoff_seconds: float = Field(default=10.0, ge=0)


# Credentials must go through the auth block so they are resolved from env vars.
_FORBIDDEN_STATIC_HEADERS = frozenset(
    {"authorization", "proxy-authorization", "x-api-key", "cookie", "api-key"}
)


class ApiEndpointConfig(_StrictModel):
    """One side of the comparison: a REST API that exposes product data."""

    name: str = Field(min_length=1)
    base_url: HttpUrl
    products_path: str = "/products"
    items_path: str | None = None  # dotted path to the product list; None = body is a list
    timeout_seconds: float = Field(default=10.0, gt=0, le=300)
    verify_tls: bool = True
    headers: dict[str, str] = Field(default_factory=dict)  # extra NON-secret headers
    auth: AuthConfig = AuthConfig()
    pagination: PaginationConfig = PaginationConfig()
    retry: RetryConfig = RetryConfig()

    @field_validator("products_path")
    @classmethod
    def _path_starts_with_slash(cls, value: str) -> str:
        if not value.startswith("/"):
            raise ValueError("products_path must start with '/'")
        return value

    @field_validator("headers")
    @classmethod
    def _no_credentials_in_headers(cls, value: dict[str, str]) -> dict[str, str]:
        bad = [h for h in value if h.lower() in _FORBIDDEN_STATIC_HEADERS]
        if bad:
            raise ValueError(f"credential headers {bad} must be configured in the auth block")
        return value

    @property
    def products_url(self) -> str:
        return str(self.base_url).rstrip("/") + self.products_path


class ProjectConfig(_StrictModel):
    name: str = Field(min_length=1)
    match_key: str = "sku"


# --------------------------------------------------------------------------
# Field mapping (Phase 4)
# --------------------------------------------------------------------------

class CanonicalType(StrEnum):
    """Type of a field in the canonical (shared) product model."""

    STRING = "string"
    INTEGER = "integer"
    DECIMAL = "decimal"
    BOOLEAN = "boolean"
    OBJECT = "object"


class RawType(StrEnum):
    """JSON type the API is *expected* to send. Anything else is a type mismatch."""

    STRING = "string"
    NUMBER = "number"    # int or float
    INTEGER = "integer"
    BOOLEAN = "boolean"
    OBJECT = "object"
    ANY = "any"


_DEFAULT_RAW_TYPE = {
    CanonicalType.STRING: RawType.STRING,
    CanonicalType.INTEGER: RawType.INTEGER,
    CanonicalType.DECIMAL: RawType.NUMBER,
    CanonicalType.BOOLEAN: RawType.BOOLEAN,
    CanonicalType.OBJECT: RawType.OBJECT,
}

_CANONICAL_NAME = r"^[a-z][a-z0-9_]*$"


def _check_transforms(specs: tuple[TransformSpec, ...]) -> tuple[TransformSpec, ...]:
    for spec in specs:
        parse_transform(spec)  # raises ValueError with a helpful message
    return specs


class FieldSpec(_StrictModel):
    """Where to find one canonical field in an API record, and how to read it."""

    path: str = Field(min_length=1)
    type: CanonicalType = CanonicalType.STRING
    raw_type: RawType | None = None  # default depends on `type`
    transforms: tuple[TransformSpec, ...] = ()
    required: bool = True  # absent key -> MISSING status (otherwise silently skipped)

    @field_validator("transforms")
    @classmethod
    def _valid_transforms(cls, value: tuple[TransformSpec, ...]) -> tuple[TransformSpec, ...]:
        return _check_transforms(value)

    @model_validator(mode="after")
    def _transforms_only_for_strings(self) -> Self:
        if self.transforms and self.type is not CanonicalType.STRING:
            raise ValueError("transforms can only be used on string fields")
        return self

    @property
    def expected_raw_type(self) -> RawType:
        return self.raw_type or _DEFAULT_RAW_TYPE[self.type]


class KeySpec(_StrictModel):
    """Where to find the match key (SKU) and how to normalise it."""

    path: str = Field(min_length=1)
    transforms: tuple[TransformSpec, ...] = ()

    @field_validator("transforms")
    @classmethod
    def _valid_transforms(cls, value: tuple[TransformSpec, ...]) -> tuple[TransformSpec, ...]:
        return _check_transforms(value)


def _check_field_names(fields: dict[str, FieldSpec]) -> dict[str, FieldSpec]:
    bad = [name for name in fields if not re.match(_CANONICAL_NAME, name)]
    if bad:
        raise ValueError(f"canonical field names must be snake_case: {bad}")
    return fields


class VariantMapping(_StrictModel):
    path: str = Field(min_length=1)  # where the variant list lives in the product
    match_key: KeySpec
    fields: dict[str, FieldSpec] = Field(default_factory=dict)

    @field_validator("fields")
    @classmethod
    def _valid_names(cls, value: dict[str, FieldSpec]) -> dict[str, FieldSpec]:
        return _check_field_names(value)


class SideMapping(_StrictModel):
    """How one API's records map onto the canonical product model."""

    match_key: KeySpec
    fields: dict[str, FieldSpec] = Field(default_factory=dict)
    variants: VariantMapping | None = None

    @field_validator("fields")
    @classmethod
    def _valid_names(cls, value: dict[str, FieldSpec]) -> dict[str, FieldSpec]:
        return _check_field_names(value)


class MappingConfig(_StrictModel):
    source: SideMapping
    destination: SideMapping

    @model_validator(mode="after")
    def _sides_are_comparable(self) -> Self:
        src, dst = self.source, self.destination
        if set(src.fields) != set(dst.fields):
            raise ValueError(
                "source and destination must map the same canonical fields; "
                f"only in source: {sorted(set(src.fields) - set(dst.fields))}, "
                f"only in destination: {sorted(set(dst.fields) - set(src.fields))}"
            )
        if (src.variants is None) != (dst.variants is None):
            raise ValueError("variants must be mapped on both sides or on neither")
        if src.variants and dst.variants and set(src.variants.fields) != set(dst.variants.fields):
            raise ValueError("source and destination must map the same variant fields")
        return self


# --------------------------------------------------------------------------
# Comparison (Phase 5)
# --------------------------------------------------------------------------

class ComparisonConfig(_StrictModel):
    """How strictly canonical values are compared. Defaults are exact."""

    decimal_tolerance: Decimal = Field(default=Decimal("0"), ge=0)  # absolute, e.g. 0.01
    case_insensitive_fields: tuple[str, ...] = ()
    ignore_fields: tuple[str, ...] = ()
    compare_variants: bool = True


class RuleConfig(_StrictModel):
    """One business rule: if a discrepancy matches every condition given, it gets this severity.

    Empty conditions match everything. Numeric conditions (``*_diff``, ``became_zero``)
    only match ``value_mismatch`` findings whose two values are numbers.
    """

    name: str = Field(min_length=1, max_length=80)
    description: str | None = None          # the business reason, shown in reports
    types: tuple[DiscrepancyType, ...] = ()
    fields: tuple[str, ...] = ()
    skus: tuple[str, ...] = ()              # shell-style patterns: "SKU-10*"
    level: Literal["any", "product", "variant"] = "any"
    min_abs_diff: Decimal | None = Field(default=None, ge=0)
    max_abs_diff: Decimal | None = Field(default=None, ge=0)
    min_pct_diff: Decimal | None = Field(default=None, ge=0)   # % of the source value
    max_pct_diff: Decimal | None = Field(default=None, ge=0)
    became_zero: bool = False               # source > 0 but destination == 0
    severity: Severity | None = None
    suppress: bool = False                  # known / accepted issue: reported, not counted

    @property
    def is_numeric(self) -> bool:
        return self.became_zero or any(
            v is not None for v in (self.min_abs_diff, self.max_abs_diff,
                                    self.min_pct_diff, self.max_pct_diff)
        )

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.severity is None and not self.suppress:
            raise ValueError(f"rule '{self.name}' needs a severity or suppress: true")
        if self.is_numeric and any(t is not DiscrepancyType.VALUE_MISMATCH for t in self.types):
            raise ValueError(
                f"rule '{self.name}': numeric conditions only apply to value_mismatch"
            )
        for low, high in ((self.min_abs_diff, self.max_abs_diff),
                          (self.min_pct_diff, self.max_pct_diff)):
            if low is not None and high is not None and low > high:
                raise ValueError(f"rule '{self.name}': minimum is greater than maximum")
        return self


class RulesConfig(_StrictModel):
    """Severity classification (Phase 6). Rules are checked in order; first match wins."""

    fail_on: Severity = Severity.HIGH
    type_severity: dict[DiscrepancyType, Severity] = Field(default_factory=dict)
    rules: tuple[RuleConfig, ...] = ()

    @model_validator(mode="after")
    def _unique_names(self) -> Self:
        names = [r.name for r in self.rules]
        dupes = sorted({n for n in names if names.count(n) > 1})
        if dupes:
            raise ValueError(f"duplicate rule names: {dupes}")
        return self


class InvestigationConfig(_StrictModel):
    """Phase 8: explanations of likely causes for the most severe findings.

    AI only explains findings; it never decides what is a discrepancy or how
    severe it is (that stays with the deterministic Phases 5 and 6).
    """

    provider: Literal["auto", "claude", "playbook"] = "auto"
    # auto: Claude when the API key env var is set, otherwise the built-in playbook
    model: str = Field(default="claude-opus-5-5", min_length=1)
    api_key_env: str = "ANTHROPIC_API_KEY"
    effort: Literal["low", "medium", "high"] = "medium"
    min_severity: Severity = Severity.HIGH
    max_products: int = Field(default=10, ge=1, le=100)
    timeout_seconds: float = Field(default=60.0, gt=0, le=600)

    @field_validator("api_key_env")
    @classmethod
    def _env_name(cls, value: str) -> str:
        if not re.fullmatch(_ENV_NAME_PATTERN, value):
            raise ValueError("api_key_env must be an environment variable NAME, not a key")
        return value


class DataSentinelConfig(_StrictModel):
    """Root of the YAML configuration file."""

    project: ProjectConfig
    source: ApiEndpointConfig
    destination: ApiEndpointConfig
    mapping: MappingConfig | None = None
    comparison: ComparisonConfig = ComparisonConfig()
    rules: RulesConfig = RulesConfig()
    investigation: InvestigationConfig = InvestigationConfig()

    @model_validator(mode="after")
    def _distinct_names(self) -> Self:
        if self.source.name == self.destination.name:
            raise ValueError("source and destination must have different names")
        return self

    @model_validator(mode="after")
    def _comparison_fields_exist(self) -> Self:
        if self.mapping is None:
            return self
        side = self.mapping.source
        known = set(side.fields) | (set(side.variants.fields) if side.variants else set())
        named = set(self.comparison.case_insensitive_fields) | set(self.comparison.ignore_fields)
        unknown = sorted(named - known)
        if unknown:
            raise ValueError(f"comparison refers to fields that are not mapped: {unknown}")
        return self

    @model_validator(mode="after")
    def _rule_fields_exist(self) -> Self:
        if self.mapping is None:
            return self
        side = self.mapping.source
        known = {"sku"} | set(side.fields) | (set(side.variants.fields) if side.variants else set())
        for rule in self.rules.rules:
            unknown = sorted(set(rule.fields) - known)
            if unknown:
                raise ValueError(
                    f"rule '{rule.name}' refers to fields that are not mapped: {unknown}"
                )
        return self
