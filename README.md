# DataSentinel AI

API-to-API data integrity testing for e-commerce and marketplace integrations.
DataSentinel compares product data from a **source** REST API with a
**destination** REST API, matched by SKU, and reports silent data corruption
(price, stock, brand, category, variants, missing products, duplicate SKUs,
nulls and type mismatches) without database access to either system.

![DataSentinel dashboard: integration health overview](docs/images/dashboard.png)

## What it does

- **Reads both APIs** with API key, Bearer or Basic login, page / offset / next-link
  paging, timeouts and retries.
- **Maps** each side's fields onto one product model, including variants (sizes, colours).
- **Compares by SKU** with exact decimals: wrong prices and stock, missing or duplicate
  products and variants, nulls, type and format problems.
- **Grades every difference** with your own business rules (critical → info) and a
  quality gate for CI (exit code 3, JUnit XML).
- **Monitors continuously**: each connection on its own timer, with issue history,
  an integrity score and a live React dashboard.
- **Explains** serious problems with an offline playbook, or Claude if you add a key.
  AI never decides what is wrong: detection and severity are deterministic.
- **Keeps secrets out** of config files, logs, reports and the browser.

## Quick start

```powershell
git clone https://github.com/ahsanjavedkh/datasentinel-ai.git
cd datasentinel-ai
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
Copy-Item .env.example .env        # then replace the two change-me values
.\.venv\Scripts\python.exe -m datasentinel.mock_apis all          # terminal 1: demo APIs
.\.venv\Scripts\datasentinel.exe serve --demo --interval 1        # terminal 2: dashboard
```

Open http://127.0.0.1:8000. Step-by-step: [Getting started](docs/getting-started.md).

## Documentation

| Guide | For |
|---|---|
| [Getting started](docs/getting-started.md) | Install, run the demo, troubleshooting |
| [Connecting real APIs](docs/connecting-real-apis.md) | Your own shop and marketplace |
| [How it works](docs/how-it-works.md) | The pipeline, scoring and issue lifecycle |
| [Configuration reference](docs/configuration.md) | Every YAML setting |
| [Security](SECURITY.md) | Where secrets go, reporting a vulnerability |
| [Contributing](CONTRIBUTING.md) / [Changelog](CHANGELOG.md) | Developers |

## Screenshots

| | |
|---|---|
| ![Connections](docs/images/connections.png) **Connections**: each source → destination pair, its score and schedule | ![Integrity Checks](docs/images/integrity-checks.png) **Integrity Checks**: every difference, from first seen to fixed |
| ![AI Investigator](docs/images/ai-investigator.png) **AI Investigator**: likely cause and fix of serious problems | ![Test Runs](docs/images/test-runs.png) **Test Runs**: every check with its result and score |
| ![Reports](docs/images/reports.png) **Reports**: CSV, JSON, text and JUnit downloads | ![Settings](docs/images/settings.png) **Settings**: Claude key and severity rules |

The sections below are the detailed technical reference.

## How the pieces fit

```
 config/datasentinel.example.yaml        .env  (secrets, git-ignored)
            |                              |
            v                              v
   config.loader  ---->  connectors.RestApiConnector  (one per API)
                          |  auth / pagination / retry / timeouts
            +-------------+--------------+
            v                            v
  mock_apis.source_api          mock_apis.destination_api
  :8001  /products               :8002  /api/v1/items
  X-API-Key, page/page_size      Bearer, offset/limit + links.next
  flat schema (truth)            nested schema + 12 injected defects
```

```
 FetchResult.items (raw, per API)
            |
            v
 mapping.FieldMapper (one per side, from the YAML `mapping:` section)
            |  path lookup, strict type check, Decimal prices, SKU normalisation
            v
 MappingResult: CanonicalProduct[] (+ unmappable records)
            |
            v
 comparison.ComparisonEngine (source vs destination, by SKU; no AI)
            |  identity: missing / unexpected / duplicate / SKU format / unmappable
            |  quality:  null / missing field / type mismatch / invalid value
            |  values:   field-by-field + variant-by-variant (Decimal, exact)
            v
 ComparisonResult
            |
            v
 rules.RulesEngine (YAML `rules:`; first matching rule wins, else type default)
            |  severity critical/high/medium/low/info, accepted issues, PASS/FAIL gate
            v
 RulesResult  -->  reporting.qa_report  -->  reports/comparison-YYYYMMDD-HHMMSS.json
            |
            v
 qa_suite (pytest): one test per product + gate  -->  reports/qa-YYYYMMDD-HHMMSS.xml (JUnit)
            |
            v
 investigation (explains only, never decides): serious products, most severe first
            |  Claude (if a key is set) or the built-in playbook  -->  "investigations" in the report
```

## Project structure

![Project files](docs/images/project-files.png)

```
datasentinel-ai/                     <- project root (open this folder in VS Code)
├── pyproject.toml                   package metadata, dependencies, pytest + ruff config
├── README.md
├── LICENSE, CHANGELOG.md, CONTRIBUTING.md, SECURITY.md
├── .github/workflows/ci.yml         GitHub Actions: lint + tests (Windows, Linux) + dashboard build
├── docs/                            guides: getting started, real APIs, how it works, configuration
├── .env.example                     template for .env (runtime settings + credentials)
├── .gitignore
├── config/
│   └── datasentinel.example.yaml    run config: both APIs, auth by env var NAME, pagination, retry
├── scripts/
│   └── verify.ps1                   one-command verification (lint, tests, live end-to-end)
├── reports/                         generated output (git-ignored)
├── .vscode/
│   ├── settings.json                interpreter + pytest discovery
│   ├── launch.json                  F5 configurations (check-config, fetch, mock APIs, tests)
│   ├── tasks.json                   "DataSentinel: verify all phases" task
│   └── extensions.json              recommended extensions
├── src/datasentinel/
│   ├── __init__.py                  version
│   ├── __main__.py                  CLI: `datasentinel check-config | fetch | map | compare | qa`
│   ├── pipeline.py                  fetch -> map -> compare -> classify for both APIs
│   ├── core/
│   │   ├── settings.py              DATASENTINEL_* env settings (pydantic-settings)
│   │   ├── logging.py               logging with automatic secret redaction
│   │   ├── json_path.py             dotted-path lookup in nested JSON
│   │   └── enums.py                 DiscrepancyType and Severity (shared vocabulary)
│   ├── config/
│   │   ├── models.py                strict Pydantic models for the YAML
│   │   └── loader.py                YAML -> validated DataSentinelConfig
│   ├── connectors/
│   │   ├── rest.py                  RestApiConnector + FetchResult
│   │   ├── auth.py                  none / api_key / bearer / basic from env vars
│   │   ├── pagination.py            none / page / offset / next_link strategies
│   │   └── errors.py                ConnectorError hierarchy, safe_url()
│   ├── mock_apis/
│   │   ├── __main__.py              `python -m datasentinel.mock_apis [source|destination|both|demo|all]`
│   │   ├── drift.py                 drifting demo stores: data that changes over time (port 8003)
│   │   ├── source_api.py            source shop API
│   │   ├── destination_api.py       marketplace API
│   │   ├── data.py                  seed data + SCENARIOS; each defect can be switched on/off
│   │   ├── server.py                run a mock API in a background thread on a free port
│   │   ├── auth.py                  constant-time API key / bearer checks
│   │   └── faults.py                delay / error / 429 injection
│   ├── mapping/
│   │   ├── engine.py                FieldMapper: raw records -> CanonicalProduct
│   │   ├── models.py                CanonicalProduct / CanonicalVariant / FieldValue / MappingResult
│   │   ├── types.py                 strict type check + conversion, FieldStatus
│   │   └── transforms.py            strip / lower / upper / collapse_whitespace / replace
│   ├── comparison/
│   │   ├── engine.py                ComparisonEngine: two MappingResults -> ComparisonResult
│   │   └── models.py                Discrepancy / DiscrepancyType / Side / ComparisonResult
│   ├── reporting/
│   │   └── qa_report.py             JSON QA report + text summary (no secrets, safe URLs)
│   ├── qa_suite/                    data QA suite run by `datasentinel qa` (checks YOUR data)
│   │   ├── conftest.py              --ds-config option, shared run, one test case per SKU
│   │   ├── session.py               runs the pipeline once per pytest session
│   │   └── test_data_integrity.py   APIs return data, SKUs usable, quality gate, per-product checks
│   ├── investigation/               Phase 8: explains likely causes (never changes findings)
│   │   ├── engine.py                picks the serious products, asks Claude or the playbook
│   │   ├── claude.py                one Claude API call per product, JSON answer, error handling
│   │   ├── prompt.py                what is sent to Claude (product data only) + answer schema
│   │   ├── playbook.py              offline explanations per discrepancy type (no key needed)
│   │   └── models.py                Explanation, Investigation, InvestigationReport
│   └── rules/
│       ├── engine.py                RulesEngine: discrepancy -> severity via YAML rules
│       └── models.py                ClassifiedDiscrepancy, RulesResult (verdict), default severities
└── tests/                           pytest suite (498 Python tests + 31 dashboard tests, checks the CODE)
    ├── conftest.py                  isolates tests from your .env and env vars
    ├── test_settings.py, test_logging.py, test_config_loader.py, test_cli.py   (Phase 1)
    ├── test_mock_*.py                                                          (Phase 2)
    ├── test_json_path.py, test_connector_auth.py, test_pagination.py,
    │   test_rest_connector.py, test_connector_with_mock_apis.py                (Phase 3)
    ├── test_mapping_transforms_and_types.py, test_mapping_config.py,
    │   test_mapping_engine.py, test_mapping_ground_truth.py                    (Phase 4)
    ├── test_comparison_engine.py, test_comparison_ground_truth.py,
    │   test_comparison_config_and_report.py                                    (Phase 5)
    ├── test_rules_engine.py, test_rules_config.py, test_rules_ground_truth.py  (Phase 6)
    ├── test_mock_defects.py, test_e2e_scenarios.py                             (Phase 7)
    ├── test_investigation.py   (Phase 8: fake Claude client, no real API calls)
```

## Setup (Windows PowerShell, Python 3.11+)

Use a short folder path (for example `C:\dev\datasentinel-ai`): Windows limits
path length, and a deeply nested folder can make `venv` creation fail.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[dev]"
Copy-Item .env.example .env        # then put your own values in .env
```

## Running

| What | Command |
|---|---|
| Verify everything (lint, tests, live end-to-end) | `.\scripts\verify.ps1` |
| Tests only | `pytest` |
| Validate config | `datasentinel check-config` |
| Start both mock APIs | `python -m datasentinel.mock_apis` (or `datasentinel-mocks`) |
| Fetch from both APIs (mocks running) | `datasentinel fetch` |
| Save raw data | `datasentinel fetch --output reports/raw.json` |
| Map both APIs to canonical products (mocks running) | `datasentinel map` (`--all` to list every product) |
| Save canonical data | `datasentinel map --output reports/canonical.json` |
| Compare both APIs and write a QA report (mocks running) | `datasentinel compare` |
| Compare without saving / to a chosen file | `datasentinel compare --no-save` / `--output reports/run.json` |
| Fail the run (exit code 3) if the quality gate fails, for CI | `datasentinel compare --fail-on` (YAML level) or `--fail-on critical` |
| Fail the run (exit code 3) on any non-accepted discrepancy | `datasentinel compare --fail-on-discrepancy` |
| Run the data QA suite: one test per product, JUnit XML + JSON report | `datasentinel qa` |
| QA suite with a stricter gate / for one product | `datasentinel qa --fail-on medium` / `datasentinel qa -- -k SKU-1002` |
| Explain the likely cause of serious findings (mocks running) | `datasentinel investigate` |
| Explain with the offline playbook only / fewer products | `datasentinel investigate --provider playbook` / `--max-products 3` |
| Live monitoring: check every integration on a timer + dashboard API on port 8000 | `datasentinel serve` (`--interval 1` = every minute) |
| Start the fixed mock APIs and the drifting demo stores | `python -m datasentinel.mock_apis all` |
| Live monitoring including the three demo stores | `datasentinel serve --demo --interval 1` |
| Mock marketplace with clean data or chosen defects | `python -m datasentinel.mock_apis --defects none` / `--defects price_mismatch,stock_mismatch` |
| Mock APIs with faults | `python -m datasentinel.mock_apis --delay 1 --fail-first-n 3 --fail-status 429` |

Mock API docs: http://127.0.0.1:8001/docs and http://127.0.0.1:8002/docs
(click **Authorize** and use the values from your `.env`).

### In VS Code

1. **File > Open Folder...** and pick the project root.
2. Install the recommended extensions when prompted.
3. **Ctrl+Shift+P > Python: Select Interpreter** and pick `.venv\Scripts\python.exe`.
4. **Run and Debug (Ctrl+Shift+D)**: `mock APIs (both)`, then `fetch`, `map`, `compare`, `qa suite`, `check-config` or `run tests`.
5. **Terminal > Run Task... > DataSentinel: verify all phases** runs the full verification.
6. The **Testing** panel (flask icon) lists every test.

## Mock APIs

| | Source (shop) | Destination (marketplace) |
|---|---|---|
| URL | http://127.0.0.1:8001/products | http://127.0.0.1:8002/api/v1/items |
| Auth | `X-API-Key` header | `Authorization: Bearer` |
| Pagination | `page` / `page_size` | `offset` / `limit` + `links.next` |
| Schema | flat (`sku`, `price`, `stock`, ...) | nested (`product_code`, `pricing.amount`, ...) |
| Items | 12 | 13 (one SKU missing, one duplicated, one extra) |

The destination contains 12 deliberate defects listed as `SCENARIOS` in
`src/datasentinel/mock_apis/data.py`. `SKU-1007` is the clean control product.

### Drifting demo stores (live demo data)

The fixed mocks never change, so a live dashboard would look frozen. `python -m
datasentinel.mock_apis demo` (or `all`, which also starts 8001/8002) runs three made-up
stores on **http://127.0.0.1:8003**, each a shop and the marketplace it syncs to. Their
data changes every minute (`--change-seconds` to change that):

| Demo store | Behaviour |
|---|---|
| Alpine Trail Shop → Peakline Market | reliable: a problem now and then, fixed quickly |
| Kitchen Corner → Hearth & Home Market | average |
| Gadget Hub → Circuit Square | unreliable: many problems, slow repairs, short outages (HTTP 503) |

The shop sells stock, restocks and changes prices; a healthy sync copies that to the
marketplace. Sometimes the sync breaks for one product (wrong price, small price drift,
stale stock, shown as sold out, missing listing or variant, wrong category, brand
spelling) and later it is repaired. The same seed always gives the same story.

`http://127.0.0.1:8003/status` lists what is broken right now: the dashboard should show
the same products. `datasentinel serve --demo` adds the three stores as connections
(from `config/demo/*.yaml`, which use the same keys as the fixed mocks). Tests check
that after every change the real pipeline reports exactly the broken products.

## Connector configuration

Each API block in the YAML supports:

| Key | Purpose |
|---|---|
| `items_path` | dotted path to the product list (`items`, `data`, `result.products`); omit if the body is a list |
| `auth` | `none`, `api_key`, `bearer`, `basic`; secrets referenced by env var name |
| `pagination.type` | `none`, `page`, `offset`, `next_link` (+ param names, `page_size`, `max_pages`) |
| `retry` | `max_attempts`, `backoff_seconds`, `max_backoff_seconds` |
| `timeout_seconds`, `verify_tls`, `headers` | transport settings; `headers` may not contain credentials |

Behaviour: timeouts, connection errors, 429 and 5xx are retried with exponential
backoff (honouring `Retry-After`); 401/403 and other 4xx fail fast; next links to
another host are refused; pagination loops and runaway paging are stopped.

## Field mapping

The `mapping:` section of the YAML says where each canonical field lives in each
API's records. Both sides must map the same canonical field names.

```yaml
mapping:
  source:
    match_key: {path: sku, transforms: [strip, upper]}
    fields:
      price: {path: price, type: decimal}
  destination:
    match_key: {path: product_code, transforms: [strip, upper]}
    fields:
      price: {path: pricing.amount, type: decimal, raw_type: string}
```

| Key | Meaning |
|---|---|
| `path` | dotted path in the record (`pricing.amount`, `options.0.sku`) |
| `type` | canonical type: `string`, `integer`, `decimal` (exact, never float), `boolean`, `object` |
| `raw_type` | JSON type the API should send (default follows `type`; `decimal` -> `number`) |
| `transforms` | string normalisation only: `strip`, `lower`, `upper`, `collapse_whitespace`, `{replace: {old, new}}` |
| `required` | `false` = absent key is skipped instead of reported as `missing` |
| `variants` | `path` to the variant list + its own `match_key` and `fields` |

Every mapped value keeps `raw`, `value` and a `status`:
`ok`, `missing`, `null`, `type_mismatch` (wrong JSON type; converted value kept when
possible, e.g. `"100"` -> 100) or `invalid` (e.g. `"abc"` as a price). The SKU is
normalised for matching but the raw SKU is kept, so format defects stay visible.
Mapping never repairs, de-duplicates or drops data: records without a usable SKU
are reported as unmappable.

## Comparison

`datasentinel compare` fetches both APIs, maps them, and compares them by SKU.
The comparison is fully deterministic: plain code, exact `Decimal` arithmetic, no AI.

| Discrepancy type | Meaning |
|---|---|
| `missing_in_destination` / `unexpected_in_destination` | SKU on one side only |
| `duplicate_sku` | the same SKU appears more than once on a side (every copy is still compared) |
| `sku_format_mismatch` | SKU only matches after normalisation (e.g. trailing space) |
| `unmappable_record` | record without a usable SKU |
| `null_value`, `missing_field`, `type_mismatch`, `invalid_value` | data-quality problems found by mapping |
| `value_mismatch` | both sides have a value and they differ |
| `missing_variant`, `unexpected_variant`, `variant_structure` | variant-level problems |

Optional `comparison:` section in the YAML:

```yaml
comparison:
  decimal_tolerance: 0          # e.g. 0.01 to accept rounding differences in prices
  case_insensitive_fields: []   # e.g. [brand]
  ignore_fields: []             # fields to skip entirely
  compare_variants: true
```

On the seed data the comparison finds exactly the 13 deliberate defects;
`SKU-1007` is reported clean. Reports go to `reports/` (git-ignored) and contain
URLs without credentials or query strings.

## Business rules and severity

Every discrepancy gets a severity: `critical` > `high` > `medium` > `low` > `info`.
The `rules:` section of the YAML lists business rules, checked top to bottom; the
first rule whose conditions all hold decides. Without a matching rule the type's
default applies (for example `missing_in_destination` = critical,
`sku_format_mismatch` = low), overridable with `type_severity`.

```yaml
rules:
  fail_on: high                 # quality gate: FAIL if any issue is high or worse
  rules:
    - name: price-off-over-5-percent
      description: Customers see a clearly wrong price.
      fields: [price]
      min_pct_diff: 5
      severity: critical
    - name: marketplace-test-listing      # known issue: reported, not counted
      skus: ["SKU-9999"]
      suppress: true
```

| Condition | Matches when |
|---|---|
| `types`, `fields` | the discrepancy type / field is in the list |
| `skus` | the SKU matches a pattern (`SKU-10*`) |
| `level` | `product` or `variant` findings only |
| `min_pct_diff`, `max_pct_diff` | difference as % of the source value (inclusive) |
| `min_abs_diff`, `max_abs_diff` | absolute difference (inclusive) |
| `became_zero` | source > 0 and destination = 0 |

Numeric conditions apply only to `value_mismatch` between two numbers. The report
shows each finding's severity and deciding rule, counts per severity, a
**PASS/FAIL verdict** and a "Fix first" list. On the seed data: critical 4,
high 4, medium 3, low 2, verdict FAIL.

## Automated QA (Phase 7)

There are two kinds of automated tests:

| | `pytest` (tests/) | `datasentinel qa` (src/datasentinel/qa_suite/) |
|---|---|---|
| Checks | DataSentinel's own code | **your data** in the configured APIs |
| Needs APIs | no (end-to-end tests start their own mock servers) | yes, the ones in the YAML |
| Fails when | the code has a bug | data breaks the business rules |

`datasentinel qa` runs the pipeline once and turns the result into pytest test cases:
the APIs returned products, every record has a usable SKU, the quality gate, and
**one test per product** (`test_product[SKU-1002]`), which fails when that product has
an issue at or above `rules.fail_on`. Lower and accepted issues are attached to the
test case in the JUnit XML but do not fail it.

| Exit code | Meaning (for CI pipelines) |
|---|---|
| 0 | all checks passed |
| 3 | the data failed the checks: block the release / sync |
| 1 | the run itself failed: API down, wrong credentials, invalid config |

The JUnit file (`reports/qa-*.xml`) is understood by GitHub Actions, GitLab, Jenkins
and Azure DevOps. The suite also runs with plain pytest:
`pytest src/datasentinel/qa_suite --ds-config config/datasentinel.example.yaml`.

The end-to-end scenarios in `tests/test_e2e_scenarios.py` start real mock servers on
free ports and cover: clean sync (PASS), full buggy sync (FAIL), each of the 12
defects on its own with its expected severity, recovery from 500/503/429 outages,
lasting outages, slow APIs (timeouts), unreachable APIs, wrong and missing
credentials (never leaked), and the `qa` command and its reports.

## Discrepancy investigation (Phase 8)

`datasentinel investigate` runs the normal comparison, then explains the most serious
products: the **likely cause**, a **suggested fix** and **checks** to confirm it.

- **AI only explains.** Which records differ (Phase 5) and how severe it is (Phase 6)
  stay deterministic. Investigation never changes a finding, a severity or the verdict.
- **Who explains:** with `provider: auto` (default), Claude when the environment variable
  named in `api_key_env` (default `ANTHROPIC_API_KEY`) is set; otherwise the built-in
  **playbook**, which needs no key and sends nothing anywhere.
- **Cost guard:** only products at or above `min_severity` (default `high`), at most
  `max_products` (default 10) Claude calls per run, one call per product.
- **Never stuck:** if Claude fails for one product (rate limit, timeout, refusal, bad
  answer), that product gets the playbook explanation with a note. After a bad key,
  unknown model or no network, Claude is not called again in that run.
- **What Claude sees:** API names, SKUs, field values and the findings for the selected
  products. Never URLs, headers, credentials or the configuration. Product text is
  marked as data, so text inside a product cannot instruct Claude.
- Model `claude-opus-5-5` by default (`investigation.model`); answers are forced into a
  JSON format and validated. Server-side refusal fallback (`fallbacks: "default"`) is on.

To use Claude:

1. Sign in once with `ant auth login` (Claude Console account) and set
   `investigation.provider: claude`, **or** create an API key at
   https://platform.claude.com and add `ANTHROPIC_API_KEY=...` to your `.env`.
2. Run `datasentinel investigate`. The header shows `Investigation by Claude (claude-opus-5-5)`.

Claude API calls are billed to your Console account; `max_products` limits the number of calls.

## Live monitoring (Phase 9)

`datasentinel serve` keeps checking every integration on its own timer (default every
5 minutes) and stores the results in `data/datasentinel.db`:

- every check: status, duration, severity counts, integrity score and the full report;
- every issue: when it was **first seen**, how often it was seen again, and when it was
  **resolved** (no longer found). An API outage is an error run and fixes nothing;
- **integrity score**: share of checked data points (fields of every source product)
  that match; a product missing at the destination counts all its points as wrong;
- live updates to open dashboards through `/api/events` (Server-Sent Events).

The API (`http://127.0.0.1:8000/docs`) is what the React dashboard uses.
It listens on 127.0.0.1 only and never returns credentials.

### The dashboard (React)

The dashboard lives in `web/` (React + TypeScript + Recharts). Build it once, then
`datasentinel serve` shows it at **http://127.0.0.1:8000**:

```powershell
cd web
npm install
npm run build
cd ..
datasentinel serve
```

Overview page: KPI cards (active connections, checks today, integrity score, open
issues), integrity checks over time (chart or table), connection health with
"check now", recent issues (click one for full details), and the AI Investigator
("Investigate with AI": Claude if `ANTHROPIC_API_KEY` is set, otherwise the built-in
playbook, and it says which). Search, notifications and the "Live" indicator are in
the top bar. Everything updates by itself when a check finishes.

Connections page: every connection with its health, score, open issues, last and next
check; change how often it is checked, check now, pause, edit or remove it.
**Add connection** walks through four steps:

1. **Source API** and 2. **Destination API**: pick a ready-made setting (demo shop,
   demo marketplace, WooCommerce, Allegro, Magento, or any other REST API), adjust the
   address and login, and click **Test connection**. It reads a sample and lists the
   fields it found.
3. **Fields to compare**: DataSentinel suggests which fields match (for example
   `price` = `pricing.amount`); change them with dropdowns, then **Preview with real
   data** to see the differences the real checks would find.
4. **Name and schedule**, then save. The first check runs straight away.

The Field Mapping page changes the fields of an existing connection the same way.

Where things are saved: each connection made in the dashboard gets its own YAML file in
`config/connections/`. A key typed in the browser goes only into `.env` (under a name
like `DS_MY_SHOP_SOURCE_TOKEN`) and is never sent back to the browser: the page only
shows "Saved". Editing a connection that came from a hand-written YAML file leaves that
file unchanged and saves the new version in `config/connections/`. Removing a connection
deletes the files and keys the dashboard made for it.

The other pages:

| Page | What it is for |
|---|---|
| Integrity Checks | Every difference ever found, open or fixed. Filter by status, severity, connection or text; "Export CSV" downloads what is shown. |
| AI Investigator | Explanations of the likely cause and fix. Uses the offline playbook, or Claude when a key is saved. "Investigate all" explains every open critical/high issue. |
| Test Runs | Every check with its result, duration and score. Click one for its findings and downloads. |
| Reports | Downloads: the issue list as CSV, and each check as CSV (Excel), JSON, text or JUnit (CI tools). |
| Settings | Save or remove the Claude key, change severity levels and the quality gate per connection, see where data is stored. |

CSV files open safely in Excel: a cell that starts like a formula (`=`, `+`, `-`, `@`) gets a
leading `'` so it is shown as text and never run. The Claude key typed in Settings goes only
into `.env` as `ANTHROPIC_API_KEY`; the page only shows "Key saved".

Safety: requests that change anything must come from the dashboard itself (a special
header and same-address check), so other websites open in your browser cannot add
connections, write keys or make DataSentinel call other addresses.

Developing the dashboard: `npm run dev` (hot reload on port 5173, talks to
`datasentinel serve` on port 8000), `npm test`, `npm run typecheck`.

## Security principles

- Credentials live only in environment variables / `.env` (git-ignored).
- YAML references credentials by env var **name** (`token_env: SOURCE_API_KEY`);
  a literal token in that field fails validation, and credential headers in
  `headers` are rejected.
- All log output passes through a redactor that masks tokens, keys and passwords.
- Error messages show URLs without query strings or `user:password@`.
- Mock APIs bind to `127.0.0.1` only.
- Keys typed in the dashboard are written to `.env` only; API responses never contain
  them, and changes are refused unless they come from the dashboard page itself.
- AI is never used for deterministic comparisons; Claude only explains findings,
  receives product data only, and its key is read from the environment, never logged.

## Development phases

| Phase | Scope | State |
|---|---|---|
| 1 | Project structure, settings, secret-safe logging, YAML config | done |
| 2 | Mock source and destination APIs (FastAPI) with injected defects | done |
| 3 | Reusable REST API connector (auth, pagination, retries, timeouts) | done |
| 4 | Field mapping engine (canonical product model) | done |
| 5 | Deterministic comparison engine + QA report | done |
| 6 | Business rules, severity classification and quality gate | done |
| 7 | Pytest automation: data QA suite, JUnit reports, end-to-end scenarios | done |
| 8 | Claude-powered discrepancy investigation (with offline playbook) | done |
| 9 | Live monitoring + React dashboard: monitoring engine, API, eight dashboard pages, drifting demo stores | done |
| 10 | Documentation and GitHub release | done |

## License

[MIT](LICENSE)
