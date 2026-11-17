// Product returns (step 9, ADR 0018): the stock service owns them; prices and ownership come from Orders.
import { request } from "../../api/client";
import type { Shipment } from "./model";

export interface ReturnLine {
  product_id: number;
  quantity: number;
  unit_price_cents: number;
  disposition: "RESTOCK" | "SCRAP" | null;
}
export interface ProductReturn {
  return_id: number;
  order_id: number;
  shipment_id: number;
  warehouse_name: string;
  status: "REQUESTED" | "APPROVED" | "REJECTED" | "RECEIVED" | "REFUNDED";
  reason: string;
  rejection_reason: string | null;
  requested_at: string;
  refund_cents: number | null;
  refund_error: string | null;
  delivered_at: string;
  items: ReturnLine[];
}
export const returnLabels: Record<ProductReturn["status"], string> = {
  REQUESTED: "Demandé",
  APPROVED: "Accepté, en attente du colis",
  REJECTED: "Refusé",
  RECEIVED: "Reçu, remboursement en cours",
  REFUNDED: "Remboursé",
};
export const WINDOW_DAYS = 14;

/** Units that can still be returned per product: delivered within 14 days, minus non-rejected returns. */
export function returnable(
  parcels: Shipment[],
  returns: ProductReturn[],
  now = Date.now(),
): Record<number, number> {
  const left: Record<number, number> = {};
  for (const p of parcels) {
    if (p.status !== "DELIVERED" || !p.delivered_at) continue;
    if (now - new Date(p.delivered_at).getTime() > WINDOW_DAYS * 86400000)
      continue;
    for (const item of p.items)
      left[item.product_id] = (left[item.product_id] ?? 0) + item.quantity;
  }
  for (const r of returns) {
    if (r.status === "REJECTED") continue;
    for (const item of r.items)
      if (item.product_id in left)
        left[item.product_id] = Math.max(
          0,
          left[item.product_id] - item.quantity,
        );
  }
  return Object.fromEntries(Object.entries(left).filter(([, n]) => n > 0));
}

export const orderReturns = (orderId: string | number) =>
  request<{ returns: ProductReturn[] }>(
    "/api/inventory/returns/order/" + orderId,
  );
export const requestReturn = (
  orderId: number,
  reason: string,
  items: { product_id: number; quantity: number }[],
) =>
  request<{ returns: ProductReturn[] }>("/api/inventory/returns", {
    method: "POST",
    body: JSON.stringify({ order_id: orderId, reason, items }),
  });
export const staffReturns = (status: string) =>
  request<{ items: ProductReturn[]; open_counts: Record<string, number> }>(
    "/api/inventory/returns?limit=50" + (status ? "&status=" + status : ""),
  );
export const decideReturn = (id: number, approve: boolean, reason?: string) =>
  request<ProductReturn>(`/api/inventory/returns/${id}/decision`, {
    method: "POST",
    body: JSON.stringify(
      approve ? { approve } : { approve, rejection_reason: reason },
    ),
  });
export const receiveReturn = (
  id: number,
  lines: { product_id: number; disposition: "RESTOCK" | "SCRAP" }[],
) =>
  request<ProductReturn>(`/api/inventory/returns/${id}/reception`, {
    method: "POST",
    body: JSON.stringify({ lines }),
  });
export const refundReturn = (id: number) =>
  request<ProductReturn>(`/api/inventory/returns/${id}/refund`, {
    method: "POST",
  });
