// Logistics (steps 5 and 7): parcels, tracking and the staff dashboard. Data comes from the stock service;
// nothing is inferred here: every step shown was recorded by the database (inventory.shipment_events).
import { request } from "../../api/client";

export interface ShipmentEvent {
  status: string;
  occurred_at: string;
  location: string;
  detail: string;
}
export interface Shipment {
  shipment_id: number;
  order_id: number;
  warehouse_id: number;
  warehouse_name: string;
  warehouse_city: string;
  carrier_code: string;
  carrier_name: string;
  service_level: string;
  status: string;
  tracking_number: string | null;
  promised_at: string | null;
  created_at: string;
  shipped_at: string | null;
  delivered_at: string | null;
  delivery_attempts: number;
  items: { product_id: number; quantity: number; picking_status?: string }[];
  events: ShipmentEvent[];
  next_step_at?: string | null;
  order_sync_error?: string | null;
}
export interface Indicator {
  shipped: number;
  ship_hours_p50: number | null;
  ship_hours_p90: number | null;
  delivered: number;
  on_time_rate: number | null;
  second_attempt_rate: number | null;
  returned: number;
}
export interface Overview {
  period: { start: string; end: string };
  open_parcels: Record<string, number>;
  alerts: {
    paid_not_shipped: number;
    late_delivery: number;
    threshold_hours: number;
  };
  total: Indicator;
  warehouses: (Indicator & {
    warehouse_id: number;
    warehouse_name: string;
    warehouse_city: string;
  })[];
}
export interface LogisticsAlert {
  shipment_id: number;
  order_id: number;
  warehouse_name: string;
  status: string;
  kind: "PAID_NOT_SHIPPED" | "LATE_DELIVERY";
  alert_since: string;
  promised_at: string | null;
  tracking_number: string | null;
}

export const PATH = [
  "PENDING",
  "PICKING",
  "PACKED",
  "SHIPPED",
  "IN_TRANSIT",
  "OUT_FOR_DELIVERY",
  "DELIVERED",
];
export const FINISHED = ["DELIVERED", "RETURNED", "CANCELLED"];
export const shipmentLabels: Record<string, string> = {
  PENDING: "Commande payée, en attente de préparation",
  PICKING: "En préparation",
  PACKED: "Colis emballé",
  SHIPPED: "Remis au transporteur",
  IN_TRANSIT: "En cours d'acheminement",
  OUT_FOR_DELIVERY: "En cours de livraison",
  DELIVERED: "Livré",
  DELIVERY_FAILED: "Échec de livraison",
  RETURNED: "Retourné à l'entrepôt",
  CANCELLED: "Annulé",
};
export const alertLabels: Record<LogisticsAlert["kind"], string> = {
  PAID_NOT_SHIPPED: "Payée, non expédiée",
  LATE_DELIVERY: "Livraison en retard",
};

/** Staff "advance" target of a parcel; picking and packing are explicit warehouse actions. */
export function nextStatus(status: string): string | null {
  if (status === "DELIVERY_FAILED") return "OUT_FOR_DELIVERY";
  const index = PATH.indexOf(status);
  return index >= 0 && index < PATH.length - 1 ? PATH[index + 1] : null;
}

/** Late = the carrier's promise has passed and the parcel is neither delivered nor finished. */
export function isLate(
  s: Pick<Shipment, "status" | "promised_at">,
  now = Date.now(),
) {
  return (
    !!s.promised_at &&
    !FINISHED.includes(s.status) &&
    new Date(s.promised_at).getTime() < now
  );
}

export const rate = (value: number | null) =>
  value == null
    ? "—"
    : (value * 100).toLocaleString("fr-FR", { maximumFractionDigits: 1 }) +
      " %";
export const hours = (value: number | null) =>
  value == null
    ? "—"
    : value.toLocaleString("fr-FR", { maximumFractionDigits: 1 }) + " h";

export const orderTracking = (orderId: string | number) =>
  request<{ order_id: number; shipments: Shipment[] }>(
    "/api/inventory/shipments/order/" + orderId,
  );
export const logisticsOverview = (
  start?: string,
  end?: string,
  includeTest = false,
) =>
  request<Overview>(
    "/api/inventory/logistics/overview?" +
      new URLSearchParams({
        ...(start && end ? { start, end } : {}),
        include_test: String(includeTest),
      }).toString(),
  );
export const logisticsAlerts = (limit = 100, includeTest = false) =>
  request<{
    counts: Overview["alerts"];
    threshold_hours: number;
    items: LogisticsAlert[];
  }>(
    `/api/inventory/logistics/alerts?limit=${limit}&include_test=${includeTest}`,
  );
export const shipmentsInProgress = (status: string, includeTest = false) =>
  request<{ items: Shipment[]; open_counts: Record<string, number> }>(
    `/api/inventory/shipments?limit=50&include_test=${includeTest}` +
      (status ? "&status=" + status : ""),
  );
export const shipmentDetail = (id: number) =>
  request<Shipment>("/api/inventory/shipments/" + id);
export const advanceShipment = (id: number, status: string) =>
  request<Shipment>(`/api/inventory/shipments/${id}/advance`, {
    method: "POST",
    body: JSON.stringify({ status }),
  });
export const pickShipment = (id: number) =>
  request<Shipment>(`/api/inventory/shipments/${id}/pick`, { method: "POST" });
