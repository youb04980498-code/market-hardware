import { describe, expect, it } from "vitest";
import { freeShippingHint, shippingLabel } from "./shipping";

describe("shipping display", () => {
  it("shows the fee charged, a waived fee or a free delivery", () => {
    expect(shippingLabel({ shipping_cents: 590 })).toMatch(/Livraison : 5,90/);
    expect(
      shippingLabel({ shipping_cents: 0, shipping_waived_cents: 590 }),
    ).toMatch(/offerte par le code/);
    expect(shippingLabel({ shipping_cents: 0 })).toBe("Livraison offerte");
  });

  it("says nothing for orders recorded before shipping fees", () => {
    expect(shippingLabel({})).toBeNull();
  });

  it("tells how much is left before free delivery, after the discount", () => {
    const cart = {
      shipping_cents: 590,
      free_shipping_from_cents: 10000,
      subtotal_cents: 9000,
      discount_cents: 500,
    };
    expect(freeShippingHint(cart)).toMatch(/Plus que 15,00/);
    expect(freeShippingHint({ ...cart, shipping_cents: 0 })).toBeNull();
    expect(
      freeShippingHint({ ...cart, free_shipping_from_cents: null }),
    ).toBeNull();
  });
});
