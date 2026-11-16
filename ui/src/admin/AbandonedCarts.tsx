// Step 8 (ADR 0017): shopping funnel and abandoned carts, from the clickstream (history + live Spark sessions).
import { request } from "../api/client";
import { money } from "../shared/utils";
import { useAdminResource } from "./useAdminResource";
import { Kpi, Panel, ResourceState, Badge, type Range } from "./components";
import { dateTime, integer } from "./data";

interface Day {
  day: string;
  sessions: number;
  product_views: number;
  cart_sessions: number;
  checkout_sessions: number;
  orders: number;
  abandoned_carts: number;
  abandoned_value_cents: number;
  source: "generated_history" | "live";
}
interface Funnel {
  period: { start: string; end: string };
  total: Omit<Day, "day" | "source"> & {
    abandonment_rate: number | null;
    conversion_rate: number | null;
  };
  days: Day[];
  abandoned_carts: {
    session_id: string;
    ended_at: string;
    cart_value_cents: number;
    reached_checkout: boolean;
    source: string;
    items: { product_id: number; quantity: number }[];
  }[];
}
const pct = (v: number | null | undefined) =>
  v == null
    ? "—"
    : (v * 100).toLocaleString("fr-FR", { maximumFractionDigits: 1 }) + " %";

export default function AbandonedCarts({ range }: { range: Range }) {
  const query =
    range.from && range.to ? `?start=${range.from}&end=${range.to}` : "";
  const funnel = useAdminResource(
    () => request<Funnel>("/api/analytics/clickstream" + query),
    "clickstream" + query,
    30000,
  );
  const f = funnel.data;
  const days = f ? [...f.days].reverse().slice(0, 31) : [];
  return (
    <Panel
      title="Parcours d'achat et paniers abandonnés"
      description="Flux de clics de la boutique : historique journalier généré, puis sessions réelles fermées par Spark après 30 min d'inactivité."
    >
      <ResourceState {...funnel} empty={f?.days.length === 0} />
      {f && (
        <>
          <div className="kpi-strip" role="group" aria-label="Parcours d'achat">
            <Kpi
              label="Sessions"
              value={integer(f.total.sessions)}
              note={`${integer(f.total.product_views)} fiches produit vues`}
            />
            <Kpi
              label="Taux d'abandon"
              value={pct(f.total.abandonment_rate)}
              note={`${integer(f.total.cart_sessions)} paniers créés`}
            />
            <Kpi
              label="Paniers abandonnés"
              value={integer(f.total.abandoned_carts)}
              note={money(f.total.abandoned_value_cents) + " laissés en panier"}
            />
            <Kpi
              label="Conversion"
              value={pct(f.total.conversion_rate)}
              note={`${integer(f.total.orders)} commandes / sessions`}
            />
          </div>
          <div className="command-table">
            <table aria-label="Parcours d'achat par jour, le plus récent d'abord">
              <thead>
                <tr>
                  <th>Jour</th>
                  <th className="numeric">Sessions</th>
                  <th className="numeric">Paniers</th>
                  <th className="numeric">Commandes</th>
                  <th className="numeric">Abandon</th>
                  <th className="numeric">Valeur abandonnée</th>
                  <th>Source</th>
                </tr>
              </thead>
              <tbody>
                {days.map((d) => (
                  <tr key={d.day}>
                    <td>{d.day}</td>
                    <td className="numeric">{integer(d.sessions)}</td>
                    <td className="numeric">{integer(d.cart_sessions)}</td>
                    <td className="numeric">{integer(d.orders)}</td>
                    <td className="numeric">
                      {pct(
                        d.cart_sessions
                          ? d.abandoned_carts / d.cart_sessions
                          : null,
                      )}
                    </td>
                    <td className="numeric">
                      {money(d.abandoned_value_cents)}
                    </td>
                    <td>
                      <Badge
                        value={d.source === "live" ? "Direct" : "Historique"}
                        tone={d.source === "live" ? "good" : "neutral"}
                      />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <h3>Derniers paniers abandonnés</h3>
          {f.abandoned_carts.length === 0 ? (
            <p className="inline-note">
              Aucun panier abandonné en direct sur la période.
            </p>
          ) : (
            <div className="command-table">
              <table>
                <thead>
                  <tr>
                    <th>Dernière activité</th>
                    <th className="numeric">Valeur</th>
                    <th className="numeric">Articles</th>
                    <th>Étape atteinte</th>
                    <th>Origine</th>
                  </tr>
                </thead>
                <tbody>
                  {f.abandoned_carts.map((c) => (
                    <tr key={c.session_id}>
                      <td>{dateTime(c.ended_at)}</td>
                      <td className="numeric">{money(c.cart_value_cents)}</td>
                      <td className="numeric">
                        {integer(
                          c.items.reduce((sum, i) => sum + i.quantity, 0),
                        )}
                      </td>
                      <td>
                        {c.reached_checkout ? "Commande commencée" : "Panier"}
                      </td>
                      <td>
                        {c.source === "generator" ? "Générateur" : "Boutique"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </Panel>
  );
}
