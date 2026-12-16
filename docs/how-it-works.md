# How it works

DataSentinel answers one question: **does the destination show the same products as the
source?** It reads both APIs, translates both into one shared product model, compares
them SKU by SKU, and grades every difference by business impact.

```mermaid
flowchart LR
    S[Source API<br/>shop / PIM] -->|HTTP, auth,<br/>paging, retries| C1[Connector]
    D[Destination API<br/>marketplace] --> C2[Connector]
    C1 --> M1[Field mapping]
    C2 --> M2[Field mapping]
    M1 --> CMP[Comparison<br/>by SKU]
    M2 --> CMP
    CMP --> R[Rules &<br/>severity]
    R --> REP[Reports<br/>JSON · CSV · JUnit]
    R --> AI[Investigation<br/>playbook or Claude]
    R --> MON[Monitoring<br/>history · score]
    MON --> UI[Dashboard]
```

## The steps

| Step | Module | What it does |
|---|---|---|
| Connect | `connectors/` | Calls the API with the configured login (API key header, Bearer, Basic), follows paging (page numbers, offset, next links), retries on timeouts, 429 and 5xx with back-off, and refuses next links to another host so keys cannot leak. |
| Map | `mapping/` | Reads each field from its path (`pricing.amount`), applies representation clean-ups (`strip`, `upper`, `replace`), and checks the JSON type. A price sent as text where a number is expected is reported, never silently fixed. |
| Compare | `comparison/` | Matches products and variants by SKU and reports: missing, unexpected, duplicate, SKU format, value, null, missing field, type and variant differences. Decimals are compared exactly (no float rounding errors). |
| Grade | `rules/` | Gives each difference a severity (critical → info) using your YAML rules, for example "stock dropped to 0 → critical", "price off by 5 % or more → critical". The **quality gate** fails a run when something reaches `fail_on`. |
| Explain | `investigation/` | For serious products only: the built-in playbook (offline, free) or Claude suggests the likely cause, a fix and what to check. |
| Monitor | `monitor/` | Runs every connection on its own timer, stores each check and each issue's life (first seen, seen again, resolved) in SQLite, computes the integrity score and pushes live updates to the dashboard. |
| Show | `web/` | The React dashboard, served by the same process on port 8000. |

## The rule that matters most

**AI never decides what is wrong or how serious it is.** Detection, comparison and
severity are deterministic code driven by your configuration: the same data always
gives the same result, and every finding can be traced to a field and a rule. AI is used
only afterwards, to *explain* findings in plain language, and only if you enable it.

## Integrity score

The share of checked data points that match: every mapped field of every source product
(and variant) counts as one point. A product missing at the destination counts all of
its points as wrong. 100 % means every field of every product matches.

## Issue lifecycle

An issue is identified by product, type and location (for example
`SKU-1002 · value_mismatch · price`).

- **New**: found for the first time.
- **Seen again**: still there at the next check (the "Checks" count goes up).
- **Resolved**: a successful check no longer finds it.
- A check that **could not run** (API down, wrong key) resolves nothing.

## Demo data

- **Fixed mocks** (ports 8001/8002): 12 products with 12 planted defects that always give
  the same 13 findings. Used by the tests and `verify.ps1`.
- **Drifting demo stores** (port 8003): three made-up stores whose data changes every
  minute, so the dashboard has something to show. `/status` lists what is broken.

## Project layout

```
src/datasentinel/
  config/         YAML models and loader (validated with Pydantic)
  connectors/     REST connector, auth, pagination, errors
  mapping/        field mapping, transforms, type checks
  comparison/     comparison engine and report model
  rules/          severity rules and quality gate
  reporting/      text, JSON, CSV and JUnit output
  investigation/  playbook and Claude explanations
  qa_suite/       pytest-based data QA suite (`datasentinel qa`)
  monitor/        scheduler, SQLite store, dashboard API, connection wizard
  mock_apis/      demo APIs (fixed and drifting)
web/              React dashboard (built copy in web/dist)
config/           example and demo connections
tests/            Python tests;  web/src/*.test.tsx: dashboard tests
```
