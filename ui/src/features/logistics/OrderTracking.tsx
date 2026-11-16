import { useResource } from "../../hooks/useResource";
import { State } from "../../shared/State";
import { orderTracking } from "./model";
import { ShipmentTimeline } from "./ShipmentTimeline";

/** Parcels of one order (one per warehouse), refreshed while they move. */
export function OrderTracking({
  orderId,
  paid,
}: {
  orderId: string;
  paid: boolean;
}) {
  const data = useResource(() => orderTracking(orderId), orderId, 15000);
  const parcels = data.data?.shipments ?? [];
  return (
    <>
      <State {...data} />
      {data.data && parcels.length === 0 && (
        <p>
          {paid
            ? "Le colis est en cours de création."
            : "Le suivi apparaît une fois le paiement confirmé."}
        </p>
      )}
      {parcels.length > 1 && (
        <p className="small muted">
          Commande expédiée en {parcels.length} colis : les articles viennent de
          plusieurs entrepôts.
        </p>
      )}
      {parcels.map((s) => (
        <ShipmentTimeline key={s.shipment_id} shipment={s} />
      ))}
    </>
  );
}
