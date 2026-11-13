// The Saga records why a checkout ended in PAYMENT_FAILED. A stock rejection happens before any
// payment attempt, so it must not be presented to customers as a declined card.
export const STOCK_REJECTED = "INVENTORY_REJECTED";

export function isStockRejection(status: string, failureCode?: string | null) {
  return status === "PAYMENT_FAILED" && failureCode === STOCK_REJECTED;
}

export function orderMessage(
  status: string,
  complete: boolean,
  failureCode?: string | null,
) {
  if (!complete)
    return "Traitement en cours — résultat du paiement en vérification. Ne repassez pas commande.";
  if (isStockRejection(status, failureCode))
    return "Rupture de stock — commande refusée, aucun paiement débité";
  return (
    (
      {
        PAID: "Commande confirmée",
        SHIPPED: "Commande expédiée",
        DELIVERED: "Commande livrée",
        PAYMENT_FAILED: "Paiement refusé — commande non confirmée",
        CANCELLED: "Commande annulée",
        REFUNDED: "Commande remboursée",
      } as Record<string, string>
    )[status] ?? "Statut : " + status
  );
}
