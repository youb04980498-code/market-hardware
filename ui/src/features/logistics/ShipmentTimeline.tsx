import { Check, TriangleAlert, Truck } from "lucide-react";
import { isLate, shipmentLabels, type Shipment } from "./model";

const when = (v?: string | null) =>
  v
    ? new Date(v).toLocaleString("fr-FR", {
        dateStyle: "medium",
        timeStyle: "short",
      })
    : "";
const day = (v?: string | null) =>
  v ? new Date(v).toLocaleDateString("fr-FR", { dateStyle: "full" }) : "";

/** Tracking of one parcel: only the steps recorded by the database, oldest first. */
export function ShipmentTimeline({ shipment: s }: { shipment: Shipment }) {
  const late = isLate(s);
  return (
    <article className="shipment" aria-label={"Colis " + s.shipment_id}>
      <header className="shipment-head">
        <Truck size={18} aria-hidden="true" />
        <div>
          <strong>{shipmentLabels[s.status] ?? s.status}</strong>
          <small>
            Colis #{s.shipment_id} · {s.carrier_name} · depuis{" "}
            {s.warehouse_name}
            {s.tracking_number && <> · suivi {s.tracking_number}</>}
          </small>
        </div>
        {late && (
          <span className="shipment-late" role="status">
            <TriangleAlert size={14} aria-hidden="true" /> En retard
          </span>
        )}
      </header>
      {s.status === "DELIVERED" ? (
        <p className="shipment-promise">Livré le {day(s.delivered_at)}</p>
      ) : s.promised_at ? (
        <p className="shipment-promise">
          Livraison promise par le transporteur : {day(s.promised_at)}
        </p>
      ) : (
        <p className="shipment-promise">
          La date de livraison sera connue à la remise au transporteur.
        </p>
      )}
      <ol className="shipment-steps">
        {s.events.map((e, i) => (
          <li
            key={e.status + e.occurred_at}
            className={
              e.status === "DELIVERY_FAILED"
                ? "failed"
                : i === s.events.length - 1
                  ? "current"
                  : "done"
            }
          >
            <span className="shipment-marker" aria-hidden="true">
              {e.status === "DELIVERY_FAILED" ? (
                <TriangleAlert size={10} />
              ) : (
                <Check size={10} />
              )}
            </span>
            <div>
              <strong>{shipmentLabels[e.status] ?? e.status}</strong>
              <small>
                {when(e.occurred_at)}
                {e.location && " · " + e.location}
                {e.detail && " · " + e.detail}
              </small>
            </div>
          </li>
        ))}
      </ol>
    </article>
  );
}
