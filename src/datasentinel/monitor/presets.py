"""Ready-made API settings for common platforms, used by the dashboard's "Add connection".

A preset only fills in the form: address layout, login style, paging and where the
usual product fields live. Every value can be changed before saving, and nothing is
saved until the user clicks "Test connection" and "Save". Presets for real platforms
follow their public API documentation; check them against your own account.
"""

from __future__ import annotations

from typing import Any

# field hints: canonical field -> {path, raw_type?, transforms?}
Preset = dict[str, Any]

PRESETS: tuple[Preset, ...] = (
    {
        "id": "demo_shop",
        "label": "Demo shop",
        "kind": "shop",
        "description": "The built-in dummy shop (start it with: python -m datasentinel.mock_apis).",
        "base_url": "http://127.0.0.1:8001",
        "products_path": "/products",
        "items_path": "items",
        "auth": {"type": "api_key", "header_name": "X-API-Key", "token_env": "SOURCE_API_KEY"},
        "secret_hint": "Already in .env as SOURCE_API_KEY: leave empty",
        "pagination": {"type": "page", "page_param": "page", "page_size_param": "page_size",
                       "page_size": 50},
        "headers": {},
        "match_key": {"path": "sku"},
        "fields": {
            "name": {"path": "name"},
            "price": {"path": "price"},
            "currency": {"path": "currency"},
            "stock": {"path": "stock"},
            "brand": {"path": "brand"},
            "category": {"path": "category",
                         "transforms": [{"replace": {"old": "/", "new": " > "}}]},
        },
        "variants": {"path": "variants", "match_key": "sku"},
        "notes": [],
    },
    {
        "id": "demo_marketplace",
        "label": "Demo marketplace",
        "kind": "marketplace",
        "description": "The built-in dummy marketplace, with 12 planted sync mistakes.",
        "base_url": "http://127.0.0.1:8002",
        "products_path": "/api/v1/items",
        "items_path": "data",
        "auth": {"type": "bearer", "token_env": "DESTINATION_API_TOKEN"},
        "secret_hint": "Already in .env as DESTINATION_API_TOKEN: leave empty",
        "pagination": {"type": "next_link", "page_size_param": "limit", "page_size": 50,
                       "next_link_path": "links.next"},
        "headers": {},
        "match_key": {"path": "product_code"},
        "fields": {
            "name": {"path": "title"},
            "price": {"path": "pricing.amount", "raw_type": "string"},
            "currency": {"path": "pricing.currency"},
            "stock": {"path": "inventory.quantity"},
            "brand": {"path": "manufacturer"},
            "category": {"path": "category_path"},
        },
        "variants": {"path": "options", "match_key": "option_code"},
        "notes": [],
    },
    {
        "id": "woocommerce",
        "label": "WooCommerce",
        "kind": "shop",
        "description": "WordPress shop, REST API v3 (WooCommerce > Settings > Advanced).",
        "base_url": "https://your-shop.example",
        "products_path": "/wp-json/wc/v3/products",
        "items_path": None,
        "auth": {"type": "basic"},
        "secret_hint": "Consumer key as user name, consumer secret as password (Read access)",
        "pagination": {"type": "page", "page_param": "page", "page_size_param": "per_page",
                       "page_size": 100},
        "headers": {},
        "match_key": {"path": "sku"},
        "fields": {
            "name": {"path": "name"},
            "price": {"path": "price", "raw_type": "string"},
            "stock": {"path": "stock_quantity"},
        },
        "variants": None,
        "notes": ["Use the https:// address of your shop.",
                  "Prices come as text (\"19.99\"); that is normal for WooCommerce.",
                  "Variations are separate API calls and are not checked yet."],
    },
    {
        "id": "allegro",
        "label": "Allegro",
        "kind": "marketplace",
        "description": "Allegro REST API: your offers (GET /sale/offers).",
        "base_url": "https://api.allegro.pl",
        "products_path": "/sale/offers",
        "items_path": "offers",
        "auth": {"type": "bearer"},
        "secret_hint": "An OAuth access token for your Allegro account",
        "pagination": {"type": "offset", "offset_param": "offset", "limit_param": "limit",
                       "page_size": 1000},
        "headers": {"Accept": "application/vnd.allegro.public.v1+json"},
        "match_key": {"path": "external.id"},
        "fields": {
            "name": {"path": "name"},
            "price": {"path": "sellingMode.price.amount", "raw_type": "string"},
            "currency": {"path": "sellingMode.price.currency"},
            "stock": {"path": "stock.available"},
        },
        "variants": None,
        "notes": ["The SKU is read from the offer's external ID (\"sygnatura\").",
                  "Access tokens expire after about 12 hours; paste a fresh one when "
                  "checks start failing with HTTP 401."],
    },
    {
        "id": "magento",
        "label": "Magento / Adobe Commerce",
        "kind": "shop",
        "description": "Magento 2 REST API (System > Integrations, access token).",
        "base_url": "https://your-shop.example",
        "products_path": "/rest/V1/products",
        "items_path": "items",
        "auth": {"type": "bearer"},
        "secret_hint": "The integration's access token",
        "pagination": {"type": "page", "page_param": "searchCriteria[currentPage]",
                       "page_size_param": "searchCriteria[pageSize]", "page_size": 100},
        "headers": {},
        "match_key": {"path": "sku"},
        "fields": {
            "name": {"path": "name"},
            "price": {"path": "price"},
        },
        "variants": None,
        "notes": ["Magento repeats the last page when asked for one page too many; if a "
                  "check reports duplicate SKUs, change the page size by one."],
    },
    {
        "id": "custom",
        "label": "Other REST API",
        "kind": "any",
        "description": "Any JSON API that lists products (ERP, PIM, wholesaler, own system).",
        "base_url": "https://",
        "products_path": "/products",
        "items_path": None,
        "auth": {"type": "none"},
        "secret_hint": "",
        "pagination": {"type": "none", "page_size": 100},
        "headers": {},
        "match_key": None,
        "fields": {},
        "variants": None,
        "notes": [],
    },
)

_BY_ID = {p["id"]: p for p in PRESETS}


def get_preset(preset_id: str | None) -> Preset:
    return _BY_ID.get(preset_id or "custom", _BY_ID["custom"])
