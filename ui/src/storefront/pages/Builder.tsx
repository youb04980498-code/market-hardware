import { Cpu } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { composeBuild } from "../../api/market";
import { useAuth } from "../../auth/session";
import { money } from "../../shared/utils";
import type { BuildRequest, PcBuild, Product } from "../../types";
import { useCart } from "../cart";

const CATEGORY: Record<string, string> = {
  CPU: "Processeur",
  MOTHERBOARD: "Carte mère",
  RAM: "Mémoire",
  GPU: "Carte graphique",
  SSD: "Stockage",
  PSU: "Alimentation",
  CASE: "Boîtier",
  COOLER: "Refroidissement",
};
const RULE: Record<string, string> = {
  CPU_MOTHERBOARD_COMPATIBLE: "Processeur ↔ carte mère (socket, mémoire)",
  CPU_COOLER_COMPATIBLE: "Processeur ↔ ventirad (fixation, dissipation)",
  MOTHERBOARD_RAM_COMPATIBLE: "Carte mère ↔ mémoire (génération, capacité)",
  MOTHERBOARD_CASE_COMPATIBLE: "Carte mère ↔ boîtier (format)",
  MOTHERBOARD_STORAGE_COMPATIBLE: "Carte mère ↔ SSD (interface)",
  GPU_CASE_COMPATIBLE: "Carte graphique ↔ boîtier (longueur)",
  GPU_PSU_CONNECTORS_COMPATIBLE: "Carte graphique ↔ alimentation (connecteurs)",
  COOLER_CASE_COMPATIBLE: "Ventirad ↔ boîtier (hauteur)",
  POWER_BUDGET: "Puissance de l'alimentation",
  RAM_SLOTS: "Emplacements mémoire",
  BIOS_VERSION: "Version du BIOS",
};
const STATUS = { VALIDATED: "Validé", UNKNOWN: "Inconnu", FAILED: "Refusé" };

/** Step 22 (ADR 0028): the deterministic PC Build Solver behind POST /api/ai/builds. */
export default function Builder() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const add = useCart((s) => s.add);
  const [budget, setBudget] = useState("1200");
  const [usage, setUsage] = useState<BuildRequest["usage"]>("gaming");
  const [ram, setRam] = useState("");
  const [storage, setStorage] = useState("");
  const [brand, setBrand] = useState("");
  const [build, setBuild] = useState<PcBuild>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function compose(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      setBuild(
        await composeBuild({
          budget_cents: Math.round(Number(budget) * 100),
          usage,
          requirements: {
            ...(ram ? { min_ram_gb: Number(ram) } : {}),
            ...(storage ? { min_storage_gb: Number(storage) } : {}),
          },
          preferences: brand ? { cpu_brand: brand as "AMD" | "Intel" } : {},
        }),
      );
    } catch (e) {
      setBuild(undefined);
      setError(e instanceof Error ? e.message : "Service indisponible");
    } finally {
      setBusy(false);
    }
  }

  function addToCart(b: PcBuild) {
    for (const item of b.items)
      add({
        productId: String(item.product_id),
        name: item.name,
        category: item.category,
        priceCents: item.unit_price_cents,
        images: [],
      } as unknown as Product);
    navigate("/checkout?warehouse=" + b.warehouse_id);
  }

  return (
    <div className="container page builder-page">
      <Cpu size={48} />
      <h1>
        Un PC pensé pour vous.
        <br />
        <em>Chaque pièce à sa place.</em>
      </h1>
      <p>
        Le configurateur compose un PC complet avec les prix publiés, le stock
        réel d'un seul entrepôt et les compatibilités validées du graphe. Il ne
        dépasse jamais votre budget et dit quand une vérification manque.
      </p>
      {!user ? (
        <p className="panel">
          <Link to="/login?redirect=/pc-builder">Connectez-vous</Link> pour
          composer une configuration.
        </p>
      ) : (
        <form className="builder-controls panel" onSubmit={compose}>
          <label>
            Budget (€)
            <input
              type="number"
              min="100"
              max="20000"
              step="10"
              required
              value={budget}
              onChange={(e) => setBudget(e.target.value)}
            />
          </label>
          <label>
            Usage
            <select
              value={usage}
              onChange={(e) =>
                setUsage(e.target.value as BuildRequest["usage"])
              }
            >
              <option value="gaming">Jeu</option>
              <option value="creation">Création (montage, 3D)</option>
              <option value="office">Bureautique</option>
            </select>
          </label>
          <label>
            Mémoire minimale
            <select value={ram} onChange={(e) => setRam(e.target.value)}>
              <option value="">Selon l'usage</option>
              <option value="16">16 Go</option>
              <option value="32">32 Go</option>
              <option value="64">64 Go</option>
            </select>
          </label>
          <label>
            Stockage minimal
            <select
              value={storage}
              onChange={(e) => setStorage(e.target.value)}
            >
              <option value="">Selon l'usage</option>
              <option value="500">500 Go</option>
              <option value="1000">1 To</option>
              <option value="2000">2 To</option>
            </select>
          </label>
          <label>
            Processeur
            <select value={brand} onChange={(e) => setBrand(e.target.value)}>
              <option value="">Indifférent</option>
              <option value="AMD">AMD</option>
              <option value="Intel">Intel</option>
            </select>
          </label>
          <button className="button primary" disabled={busy}>
            {busy ? "Composition…" : "Composer ma configuration"}
          </button>
        </form>
      )}
      {error && <p role="alert">{error}</p>}
      {build && <BuildResult build={build} onAdd={() => addToCart(build)} />}
    </div>
  );
}

export function BuildResult({
  build,
  onAdd,
}: {
  build: PcBuild;
  onAdd: () => void;
}) {
  if (build.status === "no_feasible_build")
    return (
      <section className="panel builder-result" aria-live="polite">
        <h2>Aucune configuration possible avec ces contraintes</h2>
        <p>
          Rien n'est inventé : aucune configuration complète, compatible et en
          stock ne tient dans {money(build.budget_cents)}.
        </p>
        <ul>
          {build.adjustments.map((a) => (
            <li key={a}>{a}</li>
          ))}
        </ul>
      </section>
    );
  return (
    <section className="builder-result" aria-live="polite">
      <div className="panel builder-summary">
        <div>
          <span className="small muted">Total</span>
          <strong>{money(build.total_cents ?? 0)}</strong>
        </div>
        <div>
          <span className="small muted">Reste sur le budget</span>
          <strong>{money(build.remaining_cents ?? 0)}</strong>
        </div>
        <div>
          <span className="small muted">Expédié depuis</span>
          <strong>{build.warehouse}</strong>
        </div>
        <button className="button primary" onClick={onAdd}>
          Tout ajouter au panier
        </button>
      </div>
      <div className="panel">
        <h2>Composants</h2>
        <table>
          <thead>
            <tr>
              <th>Pièce</th>
              <th>Produit</th>
              <th>Pourquoi</th>
              <th>Prix</th>
            </tr>
          </thead>
          <tbody>
            {build.items.map((i) => (
              <tr key={i.product_id}>
                <td>{CATEGORY[i.category] ?? i.category}</td>
                <td>
                  <Link to={"/products/" + i.product_id}>{i.name}</Link>
                </td>
                <td className="small">{i.justification.split(" : ")[1]}</td>
                <td>{money(i.line_total_cents)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="panel">
        <h2>
          Preuves de compatibilité{" "}
          <span
            className={
              "pill " +
              (build.fully_validated ? "status-PAID" : "status-PENDING")
            }
          >
            {build.fully_validated
              ? "Entièrement validée"
              : "Vérifications incomplètes"}
          </span>
        </h2>
        <ul className="builder-checks">
          {build.compatibility_checks.map((c) => (
            <li key={c.rule} className={"check-" + c.status}>
              <strong>
                {STATUS[c.status]} · {RULE[c.rule] ?? c.rule}
              </strong>
              <span className="small muted">{c.evidence}</span>
            </li>
          ))}
        </ul>
      </div>
      <div className="panel">
        <h2>À savoir</h2>
        <ul>
          {build.warnings.map((w) => (
            <li key={w}>{w}</li>
          ))}
        </ul>
        {build.alternatives.length > 0 && (
          <>
            <h3>Autres possibilités</h3>
            <ul>
              {build.alternatives.map((a) => (
                <li key={a.label}>
                  {a.label} : {money(a.total_cents)} ({a.cpu}
                  {a.gpu ? " + " + a.gpu : ""})
                </li>
              ))}
            </ul>
          </>
        )}
        <p className="small muted">
          Prix lus le {new Date(build.price_checked_at).toLocaleString("fr-FR")}
          , stock lu le{" "}
          {new Date(build.stock_checked_at).toLocaleString("fr-FR")} ·
          configuration {build.build_id}
        </p>
      </div>
    </section>
  );
}
