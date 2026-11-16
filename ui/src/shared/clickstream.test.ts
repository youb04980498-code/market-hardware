import { afterEach, describe, expect, it, vi } from "vitest";
import { flush, pending, sessionId, track } from "./clickstream";
import { useCart } from "../storefront/cart";

afterEach(() => {
  pending().splice(0);
  sessionStorage.clear();
  vi.restoreAllMocks();
});

describe("storefront clickstream", () => {
  it("keeps one session until 30 minutes of inactivity", () => {
    const first = sessionId(1_000_000);
    expect(sessionId(1_000_000 + 29 * 60_000)).toBe(first);
    expect(sessionId(1_000_000 + 29 * 60_000 + 31 * 60_000)).not.toBe(first);
  });

  it("records cart changes with the quantity moved and the shown price", () => {
    const product = {
      productId: "1001",
      name: "Ryzen",
      category: "CPU",
      priceCents: 18900,
    };
    useCart.getState().clear();
    useCart.getState().add(product as never);
    useCart.getState().setQty("1001", 3);
    useCart.getState().setQty("1001", 2);
    useCart.getState().remove("1001");
    expect(
      pending().map((e) => [e.event_type, e.quantity, e.unit_price_cents]),
    ).toEqual([
      ["cart_add", 1, 18900],
      ["cart_add", 2, 18900],
      ["cart_remove", 1, 18900],
      ["cart_remove", 2, 18900],
    ]);
    expect(new Set(pending().map((e) => e.session_id)).size).toBe(1);
  });

  it("sends batches and never throws when the network fails", async () => {
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockRejectedValue(new Error("offline"));
    track("product_view", { product_id: 1001 });
    track("checkout_start");
    await expect(flush()).resolves.toBeUndefined();
    expect(fetchMock).toHaveBeenCalledOnce();
    const body = JSON.parse(String(fetchMock.mock.calls[0][1]?.body));
    expect(
      body.events.map((e: { event_type: string }) => e.event_type),
    ).toEqual(["product_view", "checkout_start"]);
    expect(Object.keys(body.events[0]).sort()).toEqual([
      "event_id",
      "event_type",
      "occurred_at",
      "product_id",
      "session_id",
    ]);
    expect(pending()).toHaveLength(0);
  });
});
