import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { CompatibilityChecker } from "./Proof";

afterEach(cleanup);

const proven = {
  status: "VALIDATED" as const,
  answer:
    "Oui : Ryzen 5 7600 et B650M PRO sont compatibles selon la règle socket_and_memory_type_match.",
  rule: "CPU_MOTHERBOARD_COMPATIBLE",
  products: [],
  proof: {
    cypher:
      "MATCH (a:Product {product_id: $from_id})-[r:COMPATIBLE]->(b) RETURN r.rule AS rule",
    parameters: {
      rule: "CPU_MOTHERBOARD_COMPATIBLE",
      from_id: 1001,
      to_id: 1007,
    },
    access_mode: "READ" as const,
    rows: [{ rule: "socket_and_memory_type_match" }],
    executed_at: "2026-12-15T16:00:00+00:00",
  },
};

describe("compatibility proof", () => {
  it("shows the graph's answer with the Cypher query, its parameters and rows", async () => {
    const check = vi.fn().mockResolvedValue(proven);
    render(<CompatibilityChecker check={check} />);
    fireEvent.click(
      screen.getByRole("button", { name: "Vérifier dans Neo4j" }),
    );
    expect(await screen.findByText("Compatible (prouvé)")).toBeInTheDocument();
    expect(screen.getByText(/MATCH \(a:Product/)).toBeInTheDocument();
    expect(screen.getByText(/"from_id":1001/)).toBeInTheDocument();
    expect(screen.getByText(/1 ligne\(s\) renvoyée\(s\)/)).toBeInTheDocument();
    expect(check).toHaveBeenCalledWith(1001, 1007);
  });

  it("says not proven when Neo4j returns no row", async () => {
    const check = vi.fn().mockResolvedValue({
      ...proven,
      status: "NOT_PROVEN",
      answer: "Non prouvé : aucune relation validée (0 ligne).",
      proof: { ...proven.proof, rows: [] },
    });
    render(<CompatibilityChecker check={check} />);
    fireEvent.click(
      screen.getByRole("button", { name: "Vérifier dans Neo4j" }),
    );
    expect(await screen.findByText("Non prouvé")).toBeInTheDocument();
    expect(screen.queryByText("Compatible (prouvé)")).not.toBeInTheDocument();
  });
});
