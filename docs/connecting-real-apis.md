# Connecting your real APIs

DataSentinel compares the products of one system (the **source**, usually your shop or
PIM) with another (the **destination**, usually a marketplace) through their APIs, by
SKU. It only **reads**: it never changes anything in either system.

## Before you start

For each side, get:

1. **The API address**, for example `https://myshop.com/wp-json/wc/v3`.
2. **A key or token.** Prefer a **read-only** key, limited to products.
3. The **product list endpoint** (the wizard templates know it for common platforms).

## Add the connection in the dashboard

**Connections → Add connection** opens a four-step wizard.

1. **Source.** Pick a template (WooCommerce, Allegro, Magento) or **Custom API**.
   Fill in the address and paste the key, then **Test connection**: it shows how many
   products were read and a sample of the data. **Where the list is** names the product list in
   the answer; under **Advanced** you set paging, timeout and extra (non-secret) headers.
2. **Destination.** The same, for the other system.
3. **Fields to compare.** DataSentinel suggests which field on one side matches which on
   the other (for example `price` ↔ `sellingMode.price.amount`), including variants
   (sizes, colours). Correct anything that is wrong. **Preview** shows exactly the
   differences a check would report.
4. **Name and schedule.** Choose how often to check (from every minute to once a day) and
   save. The first check starts immediately.

Change fields later on the **Field Mapping** page, and severities on **Settings**.

## What the templates fill in

| Template | Auth | Paging | Product key |
|---|---|---|---|
| WooCommerce | Basic (consumer key + secret) | `page` / `per_page` | `sku` |
| Allegro | Bearer token | `offset` / `limit` | `external.id` |
| Magento 2 | Bearer token | `searchCriteria[currentPage]` | `sku` |
| Custom API | any of: none, API key header, Bearer, Basic | none, page, offset or next link | you choose |

**Not supported yet**

- **Shopify** and other APIs that put the next page in an HTTP `Link` header.
- **OAuth login flows** (a browser page where you click "Allow"). Get the token yourself
  with the platform's tools and paste it as a Bearer token. Tokens that expire must be
  replaced when they do.
- Sources that are not JSON APIs (CSV/Excel files, databases).

## Where your keys go

- Keys typed in the wizard are saved only in `.env` on your computer, under generated
  names such as `DS_MY_SHOP_SOURCE_TOKEN`. The connection's settings file
  (`config/connections/<name>.yaml`) stores only that **name**.
- The dashboard never shows a saved key again; it only says "Saved".
- Keys are never written to reports, logs or exports, and are only sent to the API
  address they belong to (a "next page" link to another site is refused).

## Without the dashboard (YAML)

Every connection is a YAML file. Copy `config/datasentinel.example.yaml`, change the
`source` and `destination` blocks and the `mapping`, then:

```powershell
datasentinel check-config --config config/my-shop.yaml
datasentinel fetch --config config/my-shop.yaml --show 2
datasentinel compare --config config/my-shop.yaml
```

Put the secrets in `.env` under the names your YAML's `token_env` / `username_env` /
`password_env` refer to. See the [configuration reference](configuration.md).

## When the test fails

| Message | Meaning |
|---|---|
| HTTP 401 / 403 | Wrong key, or the key lacks permission to read products |
| HTTP 404 | Wrong address or product path |
| HTTP 429 | Too many requests: DataSentinel retries; raise the check interval |
| Timeout | The API is slow: raise the timeout under **Advanced** |
| "not found in response" | The product list is not where the template expects: fill in **Where the list is** (the name of the list in the answer) |
| "expected a list" | The address returns one object, not a list of products |
