import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { Assistant, BuildResult } from "./Builder";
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

describe("PC assistant", () => {
  const constraints = {
    budget_euros: 1200,
    usage: "gaming" as const,
    min_ram_gb: 32,
    min_storage_gb: null,
    cpu_brand: null,
  };
  const reply = {
    status: "BUILD" as const,
    reply:
      "Le Ryzen et la Radeon sont faits pour le jeu.\n\nVoici une configuration à 1 178,00 €.",
    constraints,
    constraints_source: "rules" as const,
    suggestions: {},
    suggestions_source: "llm" as const,
    explanation_source: "llm" as const,
    model: "qwen2.5:1.5b",
    llm_seconds: { extract: 5, explain: 9 },
    build,
  };

  it("shows the answer, says who read the request and passes the build on", async () => {
    const ask = vi.fn().mockResolvedValue(reply);
    const onReply = vi.fn();
    render(<Assistant onReply={onReply} ask={ask} />);
    fireEvent.change(screen.getByRole("textbox"), {
      target: { value: "Un PC pour jouer à 1 200 € avec 32 Go" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Demander" }));
    expect(await screen.findByText(/faits pour le jeu/)).toBeInTheDocument();
    expect(screen.getByText(/1 178,00 €/)).toBeInTheDocument();
    expect(
      screen.getByText(
        /Demande lue par les règles, suggestions de qwen2.5:1.5b/,
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/chiffres calculés par le solveur/),
    ).toBeInTheDocument();
    expect(ask).toHaveBeenCalledWith(
      "Un PC pour jouer à 1 200 € avec 32 Go",
      null,
    );
    expect(onReply).toHaveBeenCalledWith(reply);
  });

  it("sends the previous constraints with a follow-up, until a new request", async () => {
    const ask = vi.fn().mockResolvedValue(reply);
    render(<Assistant onReply={vi.fn()} ask={ask} />);
    const box = screen.getByRole("textbox");
    fireEvent.change(box, { target: { value: "PC jeu 1200 €" } });
    fireEvent.click(screen.getByRole("button", { name: "Demander" }));
    await screen.findByText(/faits pour le jeu/);
    fireEvent.change(box, { target: { value: "et avec 64 Go ?" } });
    fireEvent.click(screen.getByRole("button", { name: "Demander" }));
    await vi.waitFor(() => expect(ask).toHaveBeenCalledTimes(2));
    expect(ask).toHaveBeenLastCalledWith("et avec 64 Go ?", constraints);
    fireEvent.click(
      await screen.findByRole("button", { name: "Nouvelle demande" }),
    );
    expect(screen.queryByText(/faits pour le jeu/)).not.toBeInTheDocument();
  });

  it("says when the rules read the request instead of the AI", async () => {
    const ask = vi.fn().mockResolvedValue({
      ...reply,
      suggestions_source: null,
      explanation_source: "template",
    });
    render(<Assistant onReply={vi.fn()} ask={ask} />);
    fireEvent.change(screen.getByRole("textbox"), {
      target: { value: "PC 800 €" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Demander" }));
    expect(
      await screen.findByText(/assistant IA indisponible/),
    ).toBeInTheDocument();
  });

  it("applies a suggestion only when the customer confirms it", async () => {
    const ask = vi.fn().mockResolvedValue({
      ...reply,
      status: "needs_information",
      constraints: { ...constraints, usage: null },
      suggestions: { usage: "gaming" },
      build: null,
    });
    const onReply = vi.fn();
    render(<Assistant onReply={onReply} ask={ask} />);
    fireEvent.change(screen.getByRole("textbox"), {
      target: { value: "Quel PC pour 1200 € ?" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Demander" }));
    const chip = await screen.findByRole("button", {
      name: "Oui : usage jeu vidéo",
    });
    expect(ask).toHaveBeenCalledTimes(1);
    fireEvent.click(chip);
    await vi.waitFor(() => expect(ask).toHaveBeenCalledTimes(2));
    expect(ask).toHaveBeenLastCalledWith("Oui : usage jeu vidéo", {
      ...constraints,
      usage: "gaming",
    });
  });
});
