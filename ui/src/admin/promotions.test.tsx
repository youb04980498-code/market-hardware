import { describe, it, expect, afterEach, vi } from "vitest";
import { render, screen, cleanup } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import Promotions, { promoValue, type PromoCode } from "./pages/Promotions";

vi.mock("../api/client", () => ({
  request: vi.fn(() =>
    Promise.resolve({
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
    }),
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
});
