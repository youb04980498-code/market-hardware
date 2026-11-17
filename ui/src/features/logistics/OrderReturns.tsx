import { useState } from "react";
import { useResource } from "../../hooks/useResource";
import { State } from "../../shared/State";
import { money } from "../../shared/utils";
import { orderTracking } from "./model";
import {
  orderReturns,
  requestReturn,
  returnLabels,
  returnable,
  WINDOW_DAYS,
} from "./returns";

/** Customer side: returns of an order, and a request form while delivered items are within 14 days. */
export function OrderReturns({
  orderId,
  names,
}: {
  orderId: string;
  names: Record<number, string>;
}) {
  const parcels = useResource(() => orderTracking(orderId), orderId);
  const existing = useResource(() => orderReturns(orderId), orderId);
  const [quantities, setQuantities] = useState<Record<number, number>>({});
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const left =
    parcels.data && existing.data
      ? returnable(parcels.data.shipments, existing.data.returns)
      : {};
  const chosen = Object.entries(quantities)
    .filter(([, q]) => q > 0)
    .map(([product_id, quantity]) => ({
      product_id: Number(product_id),
      quantity,
    }));
  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await requestReturn(Number(orderId), reason.trim(), chosen);
      setQuantities({});
      setReason("");
      existing.retry();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Demande impossible");
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <State {...existing} />
      {existing.data?.returns.map((r) => (
        <div className="order-line" key={r.return_id}>
          <span>
            Retour #{r.return_id} : {returnLabels[r.status]}
            <small>
              {r.items
                .map(
                  (i) =>
                    `${i.quantity} × ${names[i.product_id] ?? "produit " + i.product_id}`,
                )
                .join(", ")}
              {r.rejection_reason && " · motif : " + r.rejection_reason}
            </small>
          </span>
          <strong>{r.refund_cents != null ? money(r.refund_cents) : ""}</strong>
        </div>
      ))}
      {existing.data &&
        parcels.data &&
        existing.data.returns.length === 0 &&
        Object.keys(left).length === 0 && (
          <p className="small muted">
            Aucun retour. Les articles livrés peuvent être retournés pendant{" "}
            {WINDOW_DAYS} jours après la livraison.
          </p>
        )}
      {Object.keys(left).length > 0 && (
        <form className="return-form" onSubmit={submit}>
          <p className="small muted">
            Vous pouvez retourner des articles livrés depuis moins de{" "}
            {WINDOW_DAYS} jours. Le remboursement suit la réception du colis.
          </p>
          {Object.entries(left).map(([pid, max]) => (
            <label key={pid}>
              {names[Number(pid)] ?? "Produit " + pid} (jusqu'à {max})
              <input
                type="number"
                min={0}
                max={max}
                value={quantities[Number(pid)] ?? 0}
                onChange={(e) =>
                  setQuantities((q) => ({
                    ...q,
                    [Number(pid)]: Math.max(
                      0,
                      Math.min(max, Number(e.target.value) || 0),
                    ),
                  }))
                }
              />
            </label>
          ))}
          <label>
            Motif du retour
            <textarea
              value={reason}
              minLength={3}
              maxLength={500}
              required
              onChange={(e) => setReason(e.target.value)}
            />
          </label>
          {error && (
            <p className="error" role="alert">
              {error}
            </p>
          )}
          <button
            className="button primary"
            disabled={busy || chosen.length === 0 || reason.trim().length < 3}
          >
            Demander le retour
          </button>
        </form>
      )}
    </>
  );
}
