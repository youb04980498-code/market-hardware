// Step 5b (ADR 0019): shipping fee shown to customers and staff. The amounts always come from the server.
import { money } from "./utils";

export interface ShippingFields {
  shipping_cents?: number;
  shipping_waived_cents?: number;
  free_shipping_from_cents?: number | null;
  subtotal_cents?: number;
  discount_cents?: number;
}

/** "Livraison : 5,90 €", "offerte (code)" or "offerte"; null for orders recorded before shipping fees. */
export function shippingLabel(s: ShippingFields): string | null {
  if (s.shipping_cents === undefined) return null;
  if (s.shipping_cents > 0) return "Livraison : " + money(s.shipping_cents);
  if (s.shipping_waived_cents)
    return (
      "Livraison offerte par le code (" +
      money(s.shipping_waived_cents) +
      " économisés)"
    );
  return "Livraison offerte";
}

/** Amount left before free delivery, or null when delivery is already free or there is no threshold. */
export function freeShippingHint(s: ShippingFields): string | null {
  if (
    !s.shipping_cents ||
    s.free_shipping_from_cents == null ||
    s.subtotal_cents === undefined
  )
    return null;
  const left =
    s.free_shipping_from_cents - (s.subtotal_cents - (s.discount_cents ?? 0));
  return left > 0 ? `Plus que ${money(left)} pour la livraison offerte` : null;
}
