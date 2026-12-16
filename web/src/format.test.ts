import { describe, expect, it } from "vitest";
import { endpoints, humanize, platforms, initials, periodLabel, platformLabel, showValue, signed, timeAgo,
  timeUntil } from "./format";

const NOW = Date.parse("2026-12-12T10:00:00Z");

describe("format helpers", () => {
  it("names source and destination", () => {
    expect(endpoints("source_shop → marketplace")).toEqual(["source_shop", "marketplace"]);
    expect(endpoints("a -> b")).toEqual(["a", "b"]);
    expect(endpoints("Alpine Trail Shop → Peakline Market", "demo_shop", "demo_marketplace"))
      .toEqual(["Alpine Trail Shop", "Peakline Market"]);
    expect(endpoints("My sync", "shopify", "allegro")).toEqual(["Shopify", "Allegro"]);
    expect(platforms("x → y", "shopify", "allegro")).toEqual(["Shopify", "Allegro"]);
    expect(platforms("x → y")).toEqual(["x", "y"]);
    expect(endpoints("single")).toEqual(["single", "Destination"]);
    expect(platformLabel("my_erp-system")).toBe("My Erp System");
  });

  it("shortens and humanizes", () => {
    expect(initials("WooCommerce")).toBe("WO");
    expect(initials("source_shop")).toBe("SS");
    expect(humanize("sku_format_mismatch")).toBe("SKU format mismatch");
    expect(periodLabel(1)).toBe("last 24 hours");
    expect(periodLabel(7)).toBe("last 7 days");
  });

  it("formats relative times", () => {
    expect(timeAgo(null)).toBe("never");
    expect(timeAgo("2026-12-12T09:59:40Z", NOW)).toBe("just now");
    expect(timeAgo("2026-12-12T09:55:00Z", NOW)).toBe("5 min ago");
    expect(timeAgo("2026-12-12T07:00:00Z", NOW)).toBe("3 h ago");
    expect(timeAgo("2026-12-10T10:00:00Z", NOW)).toBe("2 d ago");
    expect(timeUntil("2026-12-12T10:04:00Z", NOW)).toBe("in 4 min");
    expect(timeUntil("2026-12-12T10:00:10Z", NOW)).toBe("due now");
    expect(timeUntil(null, NOW)).toBe("not scheduled");
  });

  it("formats numbers and values", () => {
    expect(signed(0.8)).toBe("+0.8");
    expect(signed(-36.4, 0)).toBe("-36");
    expect(signed(0)).toBe("0");
    expect(showValue(null)).toBe("(missing)");
    expect(showValue("")).toBe("(empty)");
    expect(showValue(12)).toBe("12");
    expect(showValue({ a: 1 })).toBe('{"a":1}');
  });
});
