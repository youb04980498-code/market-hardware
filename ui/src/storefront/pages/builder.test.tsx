import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { BuildResult } from "./Builder";
import type { PcBuild } from "../../types";

const build: PcBuild = {
  build_id: "a4b29de366b612d6",
  status: "BUILD",
  usage: "gaming",
  budget_cents: 120000,
  total_cents: 117800,
  remaining_cents: 2200,
  warehouse_id: 1,
  warehouse: "Paris Nord (Paris)",
  performance_score: 910,
  fully_validated: false,
  items: [
    {
      category: "GPU",
      product_id: 1004,
      sku: "MH-GPU-1004",
      name: "Radeon RX 7800 XT",
      brand: "AMD",
      quantity: 1,
      unit_price_cents: 49900,
      line_total_cents: 49900,
      justification: "Carte graphique : Score graphique 94/100, 320 mm, 263 W.",
    },
  ],
  compatibility_checks: [
    {
      rule: "GPU_CASE_COMPATIBLE",
      products: [1004, 1010],
      status: "VALIDATED",
      evidence: "Neo4j COMPATIBLE R-GPU-CASE (v1)",
    },
    {
      rule: "BIOS_VERSION",
      products: [1001, 1007],
      status: "UNKNOWN",
      evidence: "Aucune version minimale de BIOS dans les fiches approuvées",
    },
  ],
  price_checked_at: "2026-11-27T10:00:00Z",
  stock_checked_at: "2026-11-27T10:00:01Z",
  warnings: ["Configuration indicative : le stock n'est pas réservé."],
  alternatives: [],
  adjustments: [],
};

afterEach(cleanup);

function show(value: PcBuild, onAdd = vi.fn()) {
  render(
    <MemoryRouter>
      <BuildResult build={value} onAdd={onAdd} />
    </MemoryRouter>,
  );
  return onAdd;
}

describe("PC builder result", () => {
  it("shows the total, the remaining budget and the warehouse", () => {
    show(build);
    expect(screen.getByText("1 178,00 €")).toBeInTheDocument();
    expect(screen.getByText("22,00 €")).toBeInTheDocument();
    expect(screen.getByText("Paris Nord (Paris)")).toBeInTheDocument();
  });

  it("never claims full validation when a check is unknown", () => {
    show(build);
    expect(screen.getByText("Vérifications incomplètes")).toBeInTheDocument();
    expect(screen.getByText(/Inconnu · Version du BIOS/)).toBeInTheDocument();
    expect(
      screen.getByText(/Validé · Carte graphique ↔ boîtier/),
    ).toBeInTheDocument();
  });

  it("adds the whole configuration to the cart", () => {
    const onAdd = show(build);
    fireEvent.click(
      screen.getByRole("button", { name: "Tout ajouter au panier" }),
    );
    expect(onAdd).toHaveBeenCalledOnce();
  });

  it("explains an infeasible request without inventing parts", () => {
    show({
      ...build,
      status: "no_feasible_build",
      items: [],
      total_cents: null,
      remaining_cents: null,
      adjustments: [
        "Budget minimum pour cet usage et ces exigences : 379,92 €.",
      ],
    });
    expect(
      screen.getByText(/Aucune configuration possible/),
    ).toBeInTheDocument();
    expect(screen.getByText(/379,92 €/)).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});
