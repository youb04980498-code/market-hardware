// Step 9 (ADR 0018): product returns for the staff — decide, receive (restock or scrap each line), refund.
import { useState } from "react";
import { Link } from "react-router-dom";
import { money } from "../shared/utils";
import { useAdminResource } from "./useAdminResource";
import { Panel, ResourceState, Tabs, Badge } from "./components";
import { dateTime } from "./data";
import {
  decideReturn,
  receiveReturn,
  refundReturn,
  returnLabels,
  staffReturns,
  type ProductReturn,
} from "../features/logistics/returns";

const STATES = [
  "REQUESTED",
  "APPROVED",
  "RECEIVED",
  "REFUNDED",
  "REJECTED",
] as const;

function Actions({ r, onDone }: { r: ProductReturn; onDone: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [reason, setReason] = useState("");
  const [disposition, setDisposition] = useState<
    Record<number, "RESTOCK" | "SCRAP">
  >({});
  async function act(action: () => Promise<unknown>) {
    setBusy(true);
    setError("");
    try {
      await action();
      onDone();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Action impossible");
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="return-actions">
      {r.status === "REQUESTED" && (
        <>
          <button
            className="admin-button"
            disabled={busy}
            onClick={() => act(() => decideReturn(r.return_id, true))}
          >
            Accepter
          </button>
          <input
            aria-label={`Motif de refus du retour ${r.return_id}`}
            placeholder="Motif de refus"
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
          <button
            className="admin-button"
            disabled={busy || reason.trim().length < 3}
            onClick={() =>
              act(() => decideReturn(r.return_id, false, reason.trim()))
            }
          >
            Refuser
          </button>
        </>
      )}
      {r.status === "APPROVED" && (
        <>
          {r.items.map((i) => (
            <label key={i.product_id}>
              {i.quantity} × #{i.product_id}
              <select
                value={disposition[i.product_id] ?? "RESTOCK"}
                onChange={(e) =>
                  setDisposition((d) => ({
                    ...d,
                    [i.product_id]: e.target.value as "RESTOCK" | "SCRAP",
                  }))
                }
              >
                <option value="RESTOCK">Remise en stock</option>
                <option value="SCRAP">Rebut</option>
              </select>
            </label>
          ))}
          <button
            className="admin-button"
            disabled={busy}
            onClick={() =>
              act(() =>
                receiveReturn(
                  r.return_id,
                  r.items.map((i) => ({
                    product_id: i.product_id,
                    disposition: disposition[i.product_id] ?? "RESTOCK",
                  })),
                ),
              )
            }
          >
            Colis reçu
          </button>
        </>
      )}
      {r.status === "RECEIVED" && (
        <button
          className="admin-button"
          disabled={busy}
          onClick={() => act(() => refundReturn(r.return_id))}
        >
          Rembourser
        </button>
      )}
      {(error || r.refund_error) && (
        <p className="command-error" role="alert">
          {error || "Dernier essai de remboursement : " + r.refund_error}
        </p>
      )}
    </div>
  );
}

export default function ReturnsPanel() {
  const [status, setStatus] = useState<string>("REQUESTED");
  const list = useAdminResource(
    () => staffReturns(status),
    "returns-" + status,
    30000,
  );
  return (
    <Panel
      title="Retours produits"
      description="Demandés par les clients dans les 14 jours suivant la livraison ; la réception remet en stock, le remboursement passe par le paiement."
    >
      <Tabs
        label="Statut des retours"
        value={status}
        onChange={setStatus}
        tabs={STATES.map((s) => ({
          id: s,
          label: returnLabels[s],
          count: list.data?.open_counts[s],
        }))}
      />
      <ResourceState {...list} empty={list.data?.items.length === 0} />
      {list.data && list.data.items.length > 0 && (
        <div className="command-table">
          <table>
            <thead>
              <tr>
                <th>Retour</th>
                <th>Commande</th>
                <th>Demandé</th>
                <th>Motif</th>
                <th className="numeric">Remboursé</th>
                <th>Statut et actions</th>
              </tr>
            </thead>
            <tbody>
              {list.data.items.map((r) => (
                <tr key={r.return_id}>
                  <td>#{r.return_id}</td>
                  <td>
                    <Link to={"/admin/orders/" + r.order_id}>
                      #{r.order_id}
                    </Link>
                  </td>
                  <td>{dateTime(r.requested_at)}</td>
                  <td>{r.reason}</td>
                  <td className="numeric">
                    {r.refund_cents != null ? money(r.refund_cents) : "—"}
                  </td>
                  <td>
                    <Badge
                      value={returnLabels[r.status]}
                      tone={
                        r.status === "REFUNDED"
                          ? "good"
                          : r.status === "REJECTED"
                            ? "bad"
                            : "warn"
                      }
                    />
                    <Actions r={r} onDone={list.retry} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}
