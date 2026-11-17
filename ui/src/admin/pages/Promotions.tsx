import { useState } from "react";
import { request } from "../../api/client";
import { categories, labels } from "../../api/market";
import { money } from "../../shared/utils";
import { useAdminResource } from "../useAdminResource";
import PurchaseLimits from "../PurchaseLimits";
import {
  PageHeader,
  Kpi,
  Panel,
  Refresh,
  ResourceState,
  Badge,
} from "../components";

type PromoKind = "PERCENT" | "AMOUNT" | "FREE_SHIPPING";
type PromoState = "ACTIVE" | "SCHEDULED" | "EXPIRED" | "EXHAUSTED" | "INACTIVE";
export interface PromoCode {
  code_id: number;
  code: string;
  description: string;
  kind: PromoKind;
  value: number;
  starts_at: string;
  ends_at: string;
  min_subtotal_cents: number;
  max_uses: number | null;
  used_count: number;
  released_count: number;
  once_per_customer: boolean;
  active: boolean;
  discount_granted_cents: number;
  revenue_cents: number;
  state: PromoState;
  targets: { product_id: number | null; category: string | null }[];
}
const stateLabels: Record<PromoState, [string, string]> = {
  ACTIVE: ["Actif", "good"],
  SCHEDULED: ["Programmé", "warn"],
  EXPIRED: ["Expiré", "neutral"],
  EXHAUSTED: ["Épuisé", "bad"],
  INACTIVE: ["Désactivé", "neutral"],
};
export const promoValue = (p: Pick<PromoCode, "kind" | "value">) =>
  p.kind === "PERCENT"
    ? `−${p.value} %`
    : p.kind === "FREE_SHIPPING"
      ? "Livraison offerte"
      : `−${money(p.value)}`;

const empty = {
  code: "",
  description: "",
  kind: "PERCENT" as PromoKind,
  value: "10",
  starts_at: "",
  ends_at: "",
  min_subtotal: "0",
  max_uses: "",
  once_per_customer: true,
  categories: [] as string[],
  product_ids: "",
};

export default function Promotions() {
  const codes = useAdminResource(
    () => request<{ items: PromoCode[] }>("/api/orders/promo-codes"),
    "promo-codes",
    30000,
  );
  const [form, setForm] = useState(empty);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const items = codes.data?.items ?? [];
  const set = (patch: Partial<typeof empty>) =>
    setForm((f) => ({ ...f, ...patch }));

  async function create(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const value =
        form.kind === "FREE_SHIPPING"
          ? 0
          : form.kind === "PERCENT"
            ? Number(form.value)
            : Math.round(Number(form.value) * 100);
      const created = await request<PromoCode>("/api/orders/promo-codes", {
        method: "POST",
        body: JSON.stringify({
          code: form.code.trim().toUpperCase(),
          description: form.description.trim(),
          kind: form.kind,
          value,
          starts_at: new Date(form.starts_at).toISOString(),
          ends_at: new Date(form.ends_at).toISOString(),
          min_subtotal_cents: Math.round(Number(form.min_subtotal) * 100),
          max_uses: form.max_uses ? Number(form.max_uses) : null,
          once_per_customer: form.once_per_customer,
          targets: {
            categories: form.categories,
            product_ids: form.product_ids
              .split(/[\s,;]+/)
              .filter(Boolean)
              .map(Number),
          },
        }),
      });
      setMessage(`Code ${created.code} créé.`);
      setForm(empty);
      codes.retry();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Création impossible");
    } finally {
      setBusy(false);
    }
  }

  async function deactivate(code: string) {
    setError("");
    setMessage("");
    try {
      await request(
        `/api/orders/promo-codes/${encodeURIComponent(code)}/deactivate`,
        { method: "POST", body: "{}" },
      );
      setMessage(`Code ${code} désactivé.`);
      codes.retry();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Désactivation impossible");
    }
  }

  const live = items.filter((p) => p.state === "ACTIVE");
  const revenue = items.reduce((s, p) => s + p.revenue_cents, 0);
  const granted = items.reduce((s, p) => s + p.discount_granted_cents, 0);
  return (
    <div className="admin-page">
      <PageHeader
        tag="PROMOTIONS / CODES"
        title="Codes promo"
        subtitle="Créez des codes, suivez leurs utilisations et le chiffre d’affaires généré."
      >
        <Refresh loading={codes.loading} onClick={codes.retry} />
      </PageHeader>
      <div className="kpi-strip">
        <Kpi
          label="Codes actifs"
          value={live.length}
          note={`${items.length} codes au total`}
        />
        <Kpi
          label="Utilisations en cours"
          value={items.reduce((s, p) => s + p.used_count, 0)}
          note={`${items.reduce((s, p) => s + p.released_count, 0)} rendues (échec, annulation, remboursement)`}
        />
        <Kpi
          label="Remises accordées"
          value={money(granted)}
          note="Commandes payées, expédiées ou livrées"
        />
        <Kpi
          label="CA avec code"
          value={money(revenue)}
          note="Montant payé après remise"
        />
      </div>
      <Panel
        title="Codes"
        description="Les limites sont garanties par la base : une utilisation est consommée atomiquement et rendue si la commande échoue."
      >
        <ResourceState {...codes} empty={!codes.loading && !items.length} />
        {message && (
          <p className="inline-note" role="status">
            {message}
          </p>
        )}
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
                    "Code",
                    "Remise",
                    "Validité",
                    "Utilisations",
                    "Remises accordées",
                    "CA avec code",
                    "État",
                    "Action",
                  ].map((h) => (
                    <th key={h}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {items.map((p) => (
                  <tr key={p.code_id}>
                    <td>
                      <strong>{p.code}</strong>
                      <small>
                        {p.description ||
                          (p.targets.length
                            ? p.targets
                                .map((t) =>
                                  t.category
                                    ? labels[t.category] || t.category
                                    : "#" + t.product_id,
                                )
                                .join(", ")
                            : "Tout le panier")}
                      </small>
                    </td>
                    <td>
                      {promoValue(p)}
                      {p.min_subtotal_cents > 0 && (
                        <small>dès {money(p.min_subtotal_cents)}</small>
                      )}
                    </td>
                    <td>
                      {new Date(p.starts_at).toLocaleDateString("fr-FR")} →{" "}
                      {new Date(p.ends_at).toLocaleDateString("fr-FR")}
                    </td>
                    <td className="numeric">
                      {p.used_count}
                      {p.max_uses !== null && ` / ${p.max_uses}`}
                      {p.once_per_customer && <small>1 par client</small>}
                    </td>
                    <td className="numeric">
                      {money(p.discount_granted_cents)}
                    </td>
                    <td className="numeric">{money(p.revenue_cents)}</td>
                    <td>
                      <Badge
                        value={stateLabels[p.state][0]}
                        tone={stateLabels[p.state][1]}
                      />
                    </td>
                    <td>
                      {p.active && (
                        <button
                          className="admin-button"
                          onClick={() => void deactivate(p.code)}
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
      </Panel>
      <Panel
        title="Nouveau code"
        description="Les conditions sont figées à la création ; seuls l’état actif, la fin et la limite restent modifiables en base."
      >
        <form className="filterbar promo-form" onSubmit={(e) => void create(e)}>
          <label>
            Code
            <input
              required
              value={form.code}
              maxLength={32}
              pattern="[A-Za-z0-9][A-Za-z0-9_\-]{2,31}"
              onChange={(e) => set({ code: e.target.value })}
            />
          </label>
          <label>
            Description
            <input
              value={form.description}
              maxLength={200}
              onChange={(e) => set({ description: e.target.value })}
            />
          </label>
          <label>
            Type
            <select
              value={form.kind}
              onChange={(e) => set({ kind: e.target.value as PromoKind })}
            >
              <option value="PERCENT">Pourcentage</option>
              <option value="AMOUNT">Montant fixe (€)</option>
              <option value="FREE_SHIPPING">Livraison offerte</option>
            </select>
          </label>
          <label hidden={form.kind === "FREE_SHIPPING"}>
            Valeur {form.kind === "PERCENT" ? "(%)" : "(€)"}
            <input
              required={form.kind !== "FREE_SHIPPING"}
              type="number"
              min={form.kind === "PERCENT" ? 1 : 0.01}
              max={form.kind === "PERCENT" ? 100 : undefined}
              step={form.kind === "PERCENT" ? 1 : 0.01}
              value={form.value}
              onChange={(e) => set({ value: e.target.value })}
            />
          </label>
          <label>
            Début
            <input
              required
              type="datetime-local"
              value={form.starts_at}
              onChange={(e) => set({ starts_at: e.target.value })}
            />
          </label>
          <label>
            Fin
            <input
              required
              type="datetime-local"
              value={form.ends_at}
              onChange={(e) => set({ ends_at: e.target.value })}
            />
          </label>
          <label>
            Panier minimum (€)
            <input
              type="number"
              min={0}
              step={0.01}
              value={form.min_subtotal}
              onChange={(e) => set({ min_subtotal: e.target.value })}
            />
          </label>
          <label>
            Utilisations max (vide = illimité)
            <input
              type="number"
              min={1}
              value={form.max_uses}
              onChange={(e) => set({ max_uses: e.target.value })}
            />
          </label>
          <label>
            Catégories ciblées (aucune = tout le panier)
            <select
              multiple
              value={form.categories}
              onChange={(e) =>
                set({
                  categories: Array.from(
                    e.target.selectedOptions,
                    (o) => o.value,
                  ),
                })
              }
            >
              {categories.map((c) => (
                <option key={c} value={c}>
                  {labels[c]}
                </option>
              ))}
            </select>
          </label>
          <label>
            Produits ciblés (identifiants)
            <input
              value={form.product_ids}
              placeholder="100002, 100045"
              onChange={(e) => set({ product_ids: e.target.value })}
            />
          </label>
          <label className="ops-toggle">
            <input
              type="checkbox"
              checked={form.once_per_customer}
              onChange={(e) => set({ once_per_customer: e.target.checked })}
            />{" "}
            Une utilisation par client
          </label>
          <button
            className="admin-button primary"
            type="submit"
            disabled={busy}
          >
            {busy ? "Création…" : "Créer le code"}
          </button>
        </form>
      </Panel>
      <PurchaseLimits />
    </div>
  );
}
