# Security

## Where secrets live

- API keys and tokens live **only** in environment variables, normally the `.env` file,
  which is git-ignored and never uploaded.
- Connection YAML files contain only the **name** of the variable
  (`token_env: SHOP_TOKEN`). A literal token there fails validation, and credential
  headers (`Authorization`, `X-API-Key`, ...) in `headers` are rejected.
- Keys typed in the dashboard are written to `.env` only. The dashboard API never returns
  them; it reports only whether a key is saved.
- Logs pass through a redactor that masks tokens, keys and passwords. Error messages show
  URLs without query strings or `user:password@`.
- Reports and exports (JSON, CSV, JUnit, text) contain product data, never credentials or
  addresses with credentials.

## What leaves your computer

- Requests to the source and destination APIs you configure, with their own keys.
  "Next page" links to another host are refused, so a key is never sent elsewhere.
- Only if you enable Claude: SKUs and field values of serious findings are sent to the
  Anthropic API to be explained. Addresses, headers and keys are never sent. Without an
  `ANTHROPIC_API_KEY` (or with `provider: playbook`) nothing is sent.

## Running the dashboard safely

- `datasentinel serve` listens on `127.0.0.1` (this computer only) and has **no login**.
  Do not expose it on a network address without putting authentication in front of it;
  the server warns when started on another address.
- Requests that change anything must come from the dashboard page itself
  (`X-DataSentinel` header, same-origin check), which blocks cross-site requests from
  other web pages.
- CSV exports neutralise cells that a spreadsheet would run as formulas.
- The demo APIs bind to `127.0.0.1` and use the throwaway values from `.env`.

## Use read-only keys

DataSentinel only reads products. Give it read-only keys limited to the product catalogue.

## Reporting a vulnerability

Please do not open a public issue. Use GitHub's **Security → Report a vulnerability**
(private advisory) on this repository, with steps to reproduce. You will get an answer
within a few days.
