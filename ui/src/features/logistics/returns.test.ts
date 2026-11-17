import { describe, expect, it } from "vitest";
import { returnable, type ProductReturn } from "./returns";
import type { Shipment } from "./model";

const day = 86400000;
const now = Date.parse("2026-11-20T12:00:00Z");
const parcel = (deliveredDaysAgo: number, status = "DELIVERED") =>
  ({
    status,
    delivered_at: new Date(now - deliveredDaysAgo * day).toISOString(),
    items: [
      { product_id: 1, quantity: 2 },
      { product_id: 2, quantity: 1 },
    ],
  }) as unknown as Shipment;
const ret = (status: ProductReturn["status"], quantity: number) =>
  ({
    status,
    items: [{ product_id: 1, quantity }],
  }) as unknown as ProductReturn;

describe("returnable quantities", () => {
  it("counts delivered units within 14 days minus non-rejected returns", () => {
    expect(returnable([parcel(3)], [ret("REQUESTED", 1)], now)).toEqual({
      1: 1,
      2: 1,
    });
    expect(returnable([parcel(3)], [ret("REJECTED", 2)], now)).toEqual({
      1: 2,
      2: 1,
    });
    expect(returnable([parcel(3)], [ret("REFUNDED", 2)], now)).toEqual({
      2: 1,
    });
  });

  it("offers nothing after 14 days or before delivery", () => {
    expect(returnable([parcel(15)], [], now)).toEqual({});
    expect(returnable([parcel(1, "IN_TRANSIT")], [], now)).toEqual({});
  });
});
