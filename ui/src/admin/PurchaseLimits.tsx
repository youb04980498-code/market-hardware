import { useState } from "react";
import { request } from "../api/client";
import { useAdminResource } from "./useAdminResource";
import { Panel, ResourceState, Badge } from "./components";

export interface PurchaseLimit {
  limit_id: number;
  product_id: number;
  max_quantity: number;
  starts_at: string;
  ends_at: string;
  reason: string;
  active: boolean;
}
export const limitState = (l: PurchaseLimit, now = Date.now()) =>
  !l.active
    ? "Désactivée"
    : now < Date.parse(l.starts_at)
      ? "Programmée"
      : now >= Date.parse(l.ends_at)
        ? "Terminée"
        : "En vigueur";

export default function PurchaseLimits() {
  const limits = useAdminResource(
    () => request<{ items: PurchaseLimit[] }>("/api/orders/purchase-limits"),
    "purchase-limits",
    30000,
  );
  const [form, setForm] = useState({
    product_id: "",
    max_quantity: "2",
    starts_at: "",
    ends_at: "",
    reason: "",
  });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const items = limits.data?.items ?? [];

  async function create(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await request("/api/orders/purchase-limits", {
        method: "POST",
        body: JSON.stringify({
          product_id: Number(form.product_id),
          max_quantity: Number(form.max_quantity),
          starts_at: new Date(form.starts_at).toISOString(),
          ends_at: new Date(form.ends_at).toISOString(),
          reason: form.reason.trim(),
        }),
      });
      setForm({ ...form, product_id: "", reason: "" });
      limits.retry();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Création impossible");
    } finally {
      setBusy(false);
    }
  }

  async function deactivate(id: number) {
    setError("");
    try {
      await request(`/api/orders/purchase-limits/${id}/deactivate`, {
        method: "POST",
        body: "{}",
      });
      limits.retry();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Désactivation impossible");
    }
  }

  return (
    <Panel
      title="Limites d’achat par client"
      description="Pendant une offre, un client ne peut pas acheter plus de N unités d’un produit. Contrôlé par la base à chaque ligne de commande, y compris pour des commandes simultanées."
    >
      <ResourceState {...limits} empty={!limits.loading && !items.length} />
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {items.length > 0 && (
        <div className="command-table">
          <table>
            <thead>
              <tr>
                {[
                  "Produit",
                  "Maximum par client",
                  "Période",
                  "Motif",
                  "État",
                  "Action",
                ].map((h) => (
                  <th key={h}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {items.map((l) => (
                <tr key={l.limit_id}>
                  <td>#{l.product_id}</td>
                  <td className="numeric">{l.max_quantity}</td>
                  <td>
                    {new Date(l.starts_at).toLocaleString("fr-FR")} →{" "}
                    {new Date(l.ends_at).toLocaleString("fr-FR")}
                  </td>
                  <td>{l.reason || "—"}</td>
                  <td>
                    <Badge
                      value={limitState(l)}
                      tone={limitState(l) === "En vigueur" ? "good" : "neutral"}
                    />
                  </td>
                  <td>
                    {l.active && (
                      <button
                        className="admin-button"
                        onClick={() => void deactivate(l.limit_id)}
                      >
                        Désactiver
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <form className="filterbar promo-form" onSubmit={(e) => void create(e)}>
        <label>
          Produit (identifiant)
          <input
            required
            type="number"
            min={1}
            value={form.product_id}
            onChange={(e) => setForm({ ...form, product_id: e.target.value })}
          />
        </label>
        <label>
          Maximum par client
          <input
            required
            type="number"
            min={1}
            value={form.max_quantity}
            onChange={(e) => setForm({ ...form, max_quantity: e.target.value })}
          />
        </label>
        <label>
          Début
          <input
            required
            type="datetime-local"
            value={form.starts_at}
            onChange={(e) => setForm({ ...form, starts_at: e.target.value })}
          />
        </label>
        <label>
          Fin
          <input
            required
            type="datetime-local"
            value={form.ends_at}
            onChange={(e) => setForm({ ...form, ends_at: e.target.value })}
          />
        </label>
        <label>
          Motif
          <input
            value={form.reason}
            maxLength={200}
            placeholder="Black Friday — stock limité"
            onChange={(e) => setForm({ ...form, reason: e.target.value })}
          />
        </label>
        <button className="admin-button primary" type="submit" disabled={busy}>
          {busy ? "Création…" : "Ajouter la limite"}
        </button>
      </form>
    </Panel>
  );
}
