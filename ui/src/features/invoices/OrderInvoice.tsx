import { useState } from "react";
import { ApiError, downloadFile, request } from "../../api/client";
import { useResource } from "../../hooks/useResource";
import { money } from "../../shared/utils";
import type { Invoice } from "../../types";

/** The order's invoice (step 20): created by the invoice worker once the payment is confirmed. */
export async function orderInvoice(orderId: string): Promise<Invoice | null> {
  try {
    return await request<Invoice>(`/api/payments/orders/${orderId}/invoice`);
  } catch (e) {
    if (e instanceof ApiError && e.code === "INVOICE_NOT_FOUND") return null;
    throw e;
  }
}

export function OrderInvoice({
  orderId,
  paid,
}: {
  orderId: string;
  paid: boolean;
}) {
  const data = useResource(
    () => (paid ? orderInvoice(orderId) : Promise.resolve(null)),
    orderId + paid,
    paid ? 4000 : 0,
  );
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const invoice = data.data;
  if (!paid)
    return (
      <p className="small muted">
        La facture est émise automatiquement une fois le paiement confirmé.
      </p>
    );
  if (data.error) return <p role="alert">{data.error}</p>;
  if (!invoice || invoice.status === "PENDING")
    return (
      <p aria-live="polite">
        Facture en cours de génération… elle apparaît ici dans quelques
        secondes.
      </p>
    );
  return (
    <div className="invoice-line">
      <p>
        Facture <strong>{invoice.invoice_number}</strong> du{" "}
        {new Date(invoice.issued_at).toLocaleDateString("fr-FR")} ·{" "}
        {money(invoice.total_cents)}
        {invoice.status === "VOID" && " · annulée"}
      </p>
      <p className="small muted">
        {invoice.emailed_at
          ? "Envoyée par e-mail le " +
            new Date(invoice.emailed_at).toLocaleString("fr-FR")
          : "Envoi par e-mail en cours…"}
      </p>
      {invoice.download_path && (
        <button
          type="button"
          disabled={busy}
          onClick={() => {
            setBusy(true);
            setError("");
            void downloadFile(
              invoice.download_path!,
              invoice.invoice_number + ".pdf",
            )
              .catch((e) => setError(e instanceof Error ? e.message : "Erreur"))
              .finally(() => setBusy(false));
          }}
        >
          {busy ? "Téléchargement…" : "Télécharger la facture (PDF)"}
        </button>
      )}
      {error && <p role="alert">{error}</p>}
    </div>
  );
}
