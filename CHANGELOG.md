# Changelog

All notable changes are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[semantic versioning](https://semver.org/).

## [1.0.0] - 2026-12-12

First public release.

### Added

- **REST connector**: API key, Bearer and Basic auth; page, offset and next-link
  pagination; timeouts, retries with back-off and `Retry-After`; same-host next links only.
- **Field mapping** onto a canonical product model, with variants, transforms and JSON
  type checks.
- **Comparison engine** by SKU with exact decimals: missing / unexpected / duplicate
  products, SKU format, values, nulls, missing fields, types and variants.
- **Business rules and severity** (critical → info) from YAML, with accepted issues and a
  quality gate (exit code 3).
- **CLI**: `check-config`, `fetch`, `map`, `compare`, `qa` (pytest data QA suite with
  JUnit XML), `investigate`, `serve`.
- **Investigation** of serious findings by an offline playbook or Claude
  (`claude-opus-5-5`), with a cost guard.
- **Live monitoring**: per-connection schedules, SQLite history, issue lifecycle,
  integrity score, Server-Sent Events.
- **React dashboard**: Overview, Connections (four-step wizard with presets for
  WooCommerce, Allegro and Magento), Field Mapping, Integrity Checks, AI Investigator,
  Test Runs, Reports (CSV / JSON / text / JUnit) and Settings (Claude key, severity rules).
- **Demo APIs**: fixed mocks with 12 planted defects, and three drifting demo stores whose
  data changes every minute.
- Documentation, `scripts/verify.ps1` and GitHub Actions CI.

### Known limitations

- No support yet for `Link`-header pagination (Shopify) or OAuth login flows.
- The dashboard has no login; it is meant for `127.0.0.1`.
