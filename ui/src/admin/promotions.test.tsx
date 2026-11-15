import { describe, it, expect, afterEach, vi } from "vitest";
import { render, screen, cleanup } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import Promotions, { promoValue, type PromoCode } from "./pages/Promotions";
import { limitState, type PurchaseLimit } from "./PurchaseLimits";

vi.mock("../api/client", () => ({
  request: vi.fn((path: string) =>
    Promise.resolve(
      path.includes("purchase-limits")
        ? { items: [] }
        : {
            items: [
              {
                code_id: 1,
                code: "BLACKFRIDAY2026",
                description: "Black Friday",
                kind: "PERCENT",
                value: 15,
                starts_at: "2026-11-27T00:00:00Z",
                ends_at: "2026-12-01T00:00:00Z",
                min_subtotal_cents: 10000,
                max_uses: 1000,
                used_count: 1000,
                released_count: 12,
                once_per_customer: true,
                active: true,
                discount_granted_cents: 1234500,
                revenue_cents: 9876500,
                state: "EXHAUSTED",
                targets: [],
              } satisfies PromoCode,
            ],
          },
    ),
  ),
}));
afterEach(cleanup);

describe("promotion codes", () => {
  it("labels percentages and amounts as discounts", () => {
    expect(promoValue({ kind: "PERCENT", value: 15 })).toBe("−15 %");
    expect(promoValue({ kind: "AMOUNT", value: 1500 })).toMatch(/^−15,00\s?€$/);
  });
  it("shows usage against the limit and the exhausted state", async () => {
    render(
      <MemoryRouter>
        <Promotions />
      </MemoryRouter>,
    );
    expect(await screen.findByText("BLACKFRIDAY2026")).toBeInTheDocument();
    expect(screen.getByText(/1000\s*\/\s*1000/)).toBeInTheDocument();
    expect(screen.getByText("Épuisé")).toBeInTheDocument();
    expect(screen.getByText(/12 rendues/)).toBeInTheDocument();
  });
  it("states whether a purchase limit applies now", () => {
    const limit: PurchaseLimit = {
      limit_id: 1,
      product_id: 100002,
      max_quantity: 2,
      starts_at: "2026-11-27T00:00:00Z",
      ends_at: "2026-12-01T00:00:00Z",
      reason: "Black Friday",
      active: true,
    };
    expect(limitState(limit, Date.parse("2026-11-28T12:00:00Z"))).toBe(
      "En vigueur",
    );
    expect(limitState(limit, Date.parse("2026-11-20T12:00:00Z"))).toBe(
      "Programmée",
    );
    expect(limitState(limit, Date.parse("2026-12-02T12:00:00Z"))).toBe(
      "Terminée",
    );
    expect(limitState({ ...limit, active: false })).toBe("Désactivée");
  });
});
