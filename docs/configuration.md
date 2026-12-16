# Configuration reference

A connection is one YAML file. `config/datasentinel.example.yaml` is a complete,
commented example. Unknown keys are rejected, so a typo is reported instead of ignored.
Check a file with `datasentinel check-config --config <file>`.

**Secrets are never written in YAML.** Auth settings name an environment variable
(`token_env: SHOP_TOKEN`); the value goes in `.env`.

## `project`

| Key | Default | Meaning |
|---|---|---|
| `name` | required | Name shown in reports |
| `match_key` | `sku` | Canonical field products are matched on |

## `source` and `destination`

| Key | Default | Meaning |
|---|---|---|
| `name` | required | Short name of the system |
| `base_url` | required | Start of the API address |
| `products_path` | `/products` | Added to `base_url` to list products |
| `items_path` | none | Dotted path to the list in the answer (`data`, `result.items`); none = the answer is the list |
| `timeout_seconds` | `10` | Per request, up to 300 |
| `verify_tls` | `true` | Keep `true` outside local testing |
| `headers` | `{}` | Extra **non-secret** headers, e.g. `Accept` |
| `auth` | none | See below |
| `pagination` | none | See below |
| `retry` | 3 attempts | See below |

### `auth`

| `type` | Also set | Sends |
|---|---|---|
| `none` | | nothing |
| `api_key` | `header_name`, `token_env` | `<header_name>: <value>` |
| `bearer` | `token_env` | `Authorization: Bearer <value>` |
| `basic` | `username_env`, `password_env` | `Authorization: Basic …` |

### `pagination`

| `type` | Keys used | Requests |
|---|---|---|
| `none` | | one request |
| `page` | `page_param` (`page`), `page_size_param` (`page_size`), `start_page` (1) | `?page=1&page_size=50`, until a short or empty page |
| `offset` | `offset_param` (`offset`), `limit_param` (`limit`) | `?offset=0&limit=50`, until a short or empty page |
| `next_link` | `next_link_path` (`links.next`), `page_size_param` | follows the URL found in the answer, same host only |

Common keys: `page_size` (50, max 1000) and `max_pages` (1000, a safety stop).

### `retry`

`max_attempts` (3, max 10), `backoff_seconds` (0.5), `max_backoff_seconds` (10).
Retries happen on timeouts, connection errors and HTTP 429, 500, 502, 503 and 504; a `Retry-After`
header is respected. 4xx errors other than 429 are not retried.

## `mapping`

Both sides map onto the same **canonical** field names (lowercase, e.g. `price`).

```yaml
mapping:
  source:
    match_key: {path: sku, transforms: [strip, upper]}
    fields:
      price: {path: price, type: decimal}
    variants:                         # optional
      path: variants
      match_key: {path: sku, transforms: [strip, upper]}
      fields:
        stock: {path: stock, type: integer}
  destination:
    match_key: {path: product_code, transforms: [strip, upper]}
    fields:
      price: {path: pricing.amount, type: decimal, raw_type: string}
```

| Field key | Default | Meaning |
|---|---|---|
| `path` | required | Dotted path in the record (`pricing.amount`) |
| `type` | `string` | Canonical type: `string`, `integer`, `decimal`, `boolean`, `object` |
| `raw_type` | from `type` | JSON type the API must send: `string`, `number`, `integer`, `boolean`, `object`, `any`. A different type is reported as a type mismatch |
| `transforms` | none | Strings only: `strip`, `lower`, `upper`, `collapse_whitespace`, `{replace: {old: "/", new: " > "}}` |
| `required` | `true` | A missing key is reported (`false`: skipped) |

Transforms only normalise how a value is written. They never hide a real difference
such as a wrong price.

## `comparison`

| Key | Default | Meaning |
|---|---|---|
| `decimal_tolerance` | `0` | Allowed absolute difference for decimals, e.g. `0.01` |
| `case_insensitive_fields` | `[]` | Fields compared ignoring case |
| `ignore_fields` | `[]` | Fields not compared |
| `compare_variants` | `true` | Compare variants too |

## `rules`

```yaml
rules:
  fail_on: high
  type_severity: {unexpected_in_destination: high}
  rules:
    - name: price-off-over-5-percent
      description: Customers see a clearly wrong price.
      fields: [price]
      min_pct_diff: 5
      severity: critical
```

Severities: `critical` > `high` > `medium` > `low` > `info`.

- `fail_on`: the quality gate. A run fails when a non-accepted finding reaches this level.
- `type_severity`: change the default severity of a finding type.
- `rules`: checked top to bottom; **the first rule whose conditions all hold decides**.
  Conditions you leave out match anything.

| Condition | Matches |
|---|---|
| `types` | finding types (list below) |
| `fields` | canonical field names |
| `skus` | patterns such as `"SKU-10*"` |
| `level` | `any`, `product` or `variant` |
| `min_pct_diff` / `max_pct_diff` | difference as % of the source value (inclusive) |
| `min_abs_diff` / `max_abs_diff` | absolute difference (inclusive) |
| `became_zero` | source above 0, destination 0 |

A rule sets `severity`, or `suppress: true` for a known, accepted issue (still reported,
not counted by the gate). Numeric conditions apply only to `value_mismatch` between two
numbers.

**Finding types and default severity**

| Type | Default |
|---|---|
| `missing_in_destination` | critical |
| `duplicate_sku`, `unmappable_record`, `null_value`, `missing_field`, `invalid_value`, `missing_variant`, `variant_structure` | high |
| `unexpected_in_destination`, `value_mismatch`, `type_mismatch`, `unexpected_variant` | medium |
| `sku_format_mismatch` | low |

## `investigation`

| Key | Default | Meaning |
|---|---|---|
| `provider` | `auto` | `auto`: Claude if the key is set, else playbook. `claude` or `playbook` to force one |
| `model` | `claude-opus-5-5` | Claude model |
| `api_key_env` | `ANTHROPIC_API_KEY` | Name of the variable holding the key |
| `effort` | `medium` | `low`, `medium` or `high` |
| `min_severity` | `high` | Explain products with findings at this level or above |
| `max_products` | `10` | Cost guard: at most this many Claude calls per run |
| `timeout_seconds` | `60` | Per Claude call |

With Claude, the SKU and the values of the selected findings are sent to the Anthropic
API. Addresses, headers and keys are never sent.

## Environment variables (`.env`)

| Variable | Default | Meaning |
|---|---|---|
| `DATASENTINEL_CONFIG_PATH` | `config/datasentinel.example.yaml` | YAML used by the CLI and for the first connection |
| `DATASENTINEL_REPORTS_DIR` | `reports` | Where CLI reports are written |
| `DATASENTINEL_DATA_DIR` | `data` | Monitoring database folder |
| `DATASENTINEL_LOG_LEVEL` | `INFO` | `DEBUG` to `CRITICAL` |
| `DATASENTINEL_HTTP_TIMEOUT_SECONDS` | `10` | Default HTTP timeout |
| your names | | The secrets your YAML refers to (`token_env` etc.) |
