// Pure display helpers (unit-tested in format.test.ts).

const PLATFORMS: Record<string, string> = {
  shopify: "Shopify", woocommerce: "WooCommerce", magento: "Magento",
  prestashop: "PrestaShop", bigcommerce: "BigCommerce", allegro: "Allegro",
  amazon: "Amazon", ebay: "eBay", etsy: "Etsy", erp: "ERP", crm: "CRM",
  hubspot: "HubSpot", baselinker: "BaseLinker",
  demo_shop: "Demo shop", demo_marketplace: "Demo marketplace", custom: "Custom API",
};

export function platformLabel(platform: string): string {
  const key = platform.trim().toLowerCase();
  if (PLATFORMS[key]) return PLATFORMS[key];
  return key.replace(/[_-]+/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

/** Source and destination names: from "A → B" in the connection name, else the platforms. */
export function endpoints(name: string, source = "custom",
                          destination = "custom"): [string, string] {
  const parts = name.split(/\s*(?:→|->)\s*/);
  if (parts.length === 2 && parts[0] && parts[1]) return [parts[0], parts[1]];
  return platforms(name, source, destination);
}

/** Source and destination platforms ("WooCommerce", "Allegro"); the name for custom APIs. */
export function platforms(name: string, source = "custom",
                          destination = "custom"): [string, string] {
  const parts = name.split(/\s*(?:→|->)\s*/);
  const left = source && source !== "custom" ? platformLabel(source) : parts[0] || "Source";
  const right = destination && destination !== "custom"
    ? platformLabel(destination) : parts[1] || "Destination";
  return [left, right];
}

export function initials(label: string): string {
  const words = label.replace(/[_-]+/g, " ").split(/\s+/).filter(Boolean);
  if (words.length > 1) return (words[0][0] + words[1][0]).toUpperCase();
  return label.slice(0, 2).toUpperCase();
}

export function humanize(code: string): string {
  const text = code.replace(/_/g, " ").replace(/\bsku\b/gi, "SKU");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export function timeAgo(iso: string | null | undefined, now = Date.now()): string {
  if (!iso) return "never";
  const seconds = Math.round((now - new Date(iso).getTime()) / 1000);
  if (seconds < 45) return "just now";
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  const days = Math.round(hours / 24);
  return `${days} d ago`;
}

export function timeUntil(iso: string | null | undefined, now = Date.now()): string {
  if (!iso) return "not scheduled";
  const seconds = Math.round((new Date(iso).getTime() - now) / 1000);
  if (seconds <= 30) return "due now";
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `in ${minutes} min`;
  return `in ${Math.round(minutes / 60)} h`;
}

export function dateTime(iso: string | null | undefined): string {
  if (!iso) return "–";
  return new Date(iso).toLocaleString(undefined, {
    day: "numeric", month: "short", hour: "2-digit", minute: "2-digit",
  });
}

export function signed(value: number, digits = 1): string {
  const rounded = Number(value.toFixed(digits));
  return `${rounded > 0 ? "+" : ""}${rounded}`;
}

export function periodLabel(days: number): string {
  return days <= 1 ? "last 24 hours" : `last ${days} days`;
}

export function showValue(value: unknown): string {
  if (value === null || value === undefined) return "(missing)";
  if (typeof value === "string") return value === "" ? "(empty)" : value;
  return JSON.stringify(value);
}

export const SEVERITY_ORDER = ["critical", "high", "medium", "low", "info"] as const;
