import { afterEach, describe, expect, it, vi } from "vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { MemoryRouter, Routes, Route } from "react-router-dom";
import Builder from "./Builder";
import { request } from "../../api/client";
vi.mock("../../api/client", () => ({ request: vi.fn() }));
const authState = vi.hoisted(() => ({
  user: { id: 1 } as { id: number } | null,
}));
vi.mock("../../auth/session", () => ({
  useAuth: () => ({ user: authState.user, loading: false }),
}));
afterEach(() => {
  authState.user = { id: 1 };
  cleanup();
  vi.resetAllMocks();
});
const mount = () =>
  render(
    <MemoryRouter>
      <Builder />
    </MemoryRouter>,
  );
describe("PC build solver", () => {
  it("never labels missing evidence as a compatible build", async () => {
    vi.mocked(request).mockResolvedValue({
      status: "no_feasible_build",
      items: [],
      reasons: ["UNKNOWN:verified_bios_revision"],
      stock_checked_at: "2026-11-13T12:00:00Z",
    });
    mount();
    fireEvent.click(screen.getByRole("button", { name: "Calculer mon PC" }));
    expect(
      await screen.findByText("Aucune configuration vérifiable"),
    ).toBeInTheDocument();
    expect(
      screen.getByText("UNKNOWN:verified_bios_revision"),
    ).toBeInTheDocument();
    expect(
      screen.queryByText("Configuration vérifiée"),
    ).not.toBeInTheDocument();
  });
  it("requires explicit confirmation of model constraints and never starts a build automatically", async () => {
    vi.mocked(request).mockResolvedValue({
      constraints: {
        budget_cents: 90000,
        usage: "office",
        requirements: {
          min_ram_gb: 16,
          min_storage_gb: 500,
          ram_kits: 1,
          storage_units: 1,
          gpu_required: false,
        },
        preferences: { cpu_brand: null },
        fees_cents: 0,
        explain: true,
      },
    });
    mount();
    fireEvent.change(screen.getByLabelText("Votre demande"), {
      target: { value: "PC bureau 900 euros" },
    });
    fireEvent.click(
      screen.getByRole("button", { name: "Proposer des paramètres" }),
    );
    await screen.findByText("Proposition à confirmer");
    expect(screen.getByLabelText("Budget total (€)")).toHaveValue(1200);
    fireEvent.click(
      screen.getByRole("button", {
        name: "Appliquer au formulaire pour vérification",
      }),
    );
    expect(screen.getByLabelText("Budget total (€)")).toHaveValue(900);
    expect(request).toHaveBeenCalledTimes(1);
  });
  it("reports connection failures and allows retry", async () => {
    vi.mocked(request).mockRejectedValue(new Error("Service indisponible"));
    mount();
    fireEvent.click(screen.getByRole("button", { name: "Calculer mon PC" }));
    await waitFor(() =>
      expect(screen.getByRole("alert")).toHaveTextContent(
        "Service indisponible",
      ),
    );
    expect(
      screen.getByRole("button", { name: "Calculer mon PC" }),
    ).toBeEnabled();
  });
});

it("gives signed-out users an enabled login action", () => {
  authState.user = null;
  render(
    <MemoryRouter initialEntries={["/pc-builder"]}>
      <Routes>
        <Route path="/pc-builder" element={<Builder />} />
        <Route path="/login" element={<h1>Login destination</h1>} />
      </Routes>
    </MemoryRouter>,
  );
  const button = screen.getByRole("button", {
    name: "Se connecter pour calculer",
  });
  expect(button).toBeEnabled();
  fireEvent.click(button);
  expect(
    screen.getByRole("heading", { name: "Login destination" }),
  ).toBeInTheDocument();
  expect(request).not.toHaveBeenCalled();
});
