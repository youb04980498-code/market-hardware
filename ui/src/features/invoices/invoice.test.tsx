import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { OrderInvoice } from "./OrderInvoice";

const issued = {
  invoice_id: 7,
  invoice_number: "FA-2026-000007",
  order_id: 501,
  payment_id: 31,
  status: "ISSUED",
  issued_at: "2026-11-27T10:30:00Z",
  total_cents: 24670,
  download_path: "/api/payments/invoices/7/pdf",
};

function answer(status: number, body: unknown) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => new Response(JSON.stringify(body), { status })),
  );
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("order invoice", () => {
  it("is never requested before the payment is confirmed", () => {
    const spy = vi.fn();
    vi.stubGlobal("fetch", spy);
    render(<OrderInvoice orderId="501" paid={false} />);
    expect(
      screen.getByText(/une fois le paiement confirmé/),
    ).toBeInTheDocument();
    expect(spy).not.toHaveBeenCalled();
  });

  it("waits while the worker has not created it yet", async () => {
    answer(404, { error: { code: "INVOICE_NOT_FOUND" } });
    render(<OrderInvoice orderId="501" paid />);
    expect(
      await screen.findByText(/en cours de génération/),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("offers the PDF once issued", async () => {
    answer(200, issued);
    render(<OrderInvoice orderId="501" paid />);
    expect(await screen.findByText("FA-2026-000007")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /Télécharger la facture/ }),
    ).toBeEnabled();
  });

  it("shows no download for a pending invoice", async () => {
    answer(200, { ...issued, status: "PENDING", download_path: null });
    render(<OrderInvoice orderId="501" paid />);
    expect(
      await screen.findByText(/en cours de génération/),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("says when the invoice was e-mailed", async () => {
    answer(200, { ...issued, emailed_at: "2026-11-27T10:30:05Z" });
    render(<OrderInvoice orderId="501" paid />);
    expect(
      await screen.findByText(/Envoyée par e-mail le/),
    ).toBeInTheDocument();
  });
});
