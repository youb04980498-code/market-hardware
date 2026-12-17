import { Cpu } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { askAssistant, composeBuild } from "../../api/market";
import { useAuth } from "../../auth/session";
import { money } from "../../shared/utils";
import type {
  BuildRequest,
  ChatConstraints,
  ChatReply,
  CompatibilityAnswer,
  PcBuild,
  Product,
} from "../../types";
import { useCart } from "../cart";
import {
  CompatibilityChecker,
  CompatibilityResult,
  ProofView,
} from "../../features/compatibility/Proof";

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

  function showAssistantResult(reply: ChatReply) {
    // The form mirrors what the assistant understood, so the customer can adjust it by hand.
    const c = reply.constraints;
    if (c.budget_euros) setBudget(String(c.budget_euros));
    if (c.usage) setUsage(c.usage);
    setRam(c.min_ram_gb ? String(c.min_ram_gb) : "");
    setStorage(c.min_storage_gb ? String(c.min_storage_gb) : "");
    setBrand(c.cpu_brand ?? "");
    setBuild(reply.build ?? undefined);
  }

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
        <>
          <Assistant onReply={showAssistantResult} />
          <CompatibilityChecker />
        </>
      )}
      {user && (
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
              {c.proof && (
                <details>
                  <summary className="small">
                    Voir la vérification détaillée
                  </summary>
                  <ProofView proof={c.proof} />
                </details>
              )}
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

const USAGE_NAME: Record<string, string> = {
  gaming: "jeu vidéo",
  creation: "création",
  office: "bureautique",
};
const SUGGESTION: Record<keyof ChatConstraints, (v: unknown) => string> = {
  budget_euros: (v) => `budget de ${v} €`,
  usage: (v) => `usage ${USAGE_NAME[String(v)] ?? v}`,
  min_ram_gb: (v) => `${v} Go de mémoire`,
  min_storage_gb: (v) => `${v} Go de stockage`,
  cpu_brand: (v) => `processeur ${v}`,
};
const EMPTY: ChatConstraints = {
  budget_euros: null,
  usage: null,
  min_ram_gb: null,
  min_storage_gb: null,
  cpu_brand: null,
};

interface Turn {
  role: "client" | "assistant";
  text: string;
  note?: string;
  compatibility?: CompatibilityAnswer | null;
}

/** Step 22b (ADR 0029): Qwen reads the request and explains; the solver alone chooses the parts. */
export function Assistant({
  onReply,
  ask = askAssistant,
}: {
  onReply: (reply: ChatReply) => void;
  ask?: typeof askAssistant;
}) {
  const [message, setMessage] = useState("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [context, setContext] = useState<ChatConstraints | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const [suggestions, setSuggestions] = useState<Partial<ChatConstraints>>({});

  async function submit(text: string, base: ChatConstraints | null) {
    setBusy(true);
    setError("");
    setTurns((t) => [...t, { role: "client", text }]);
    try {
      const reply = await ask(text, base);
      setContext(reply.constraints);
      setSuggestions(reply.suggestions ?? {});
      setTurns((t) => [
        ...t,
        {
          role: "assistant",
          text: reply.compatibility ? "" : reply.reply,
          compatibility: reply.compatibility,
          note:
            (reply.suggestions_source === "llm"
              ? `Demande lue par les règles, suggestions de ${reply.model}`
              : "Demande lue par les règles (assistant IA indisponible)") +
            (reply.explanation_source === "llm"
              ? " · explication rédigée par l'IA, chiffres calculés par le solveur"
              : ""),
        },
      ]);
      setMessage("");
      onReply(reply);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Service indisponible");
    } finally {
      setBusy(false);
    }
  }

  function send(event: React.FormEvent) {
    event.preventDefault();
    const text = message.trim();
    if (text) void submit(text, context);
  }

  /** A suggestion is applied only when the customer confirms it (step 23, ADR 0030). */
  function confirm(key: keyof ChatConstraints, value: unknown) {
    const label = SUGGESTION[key](value);
    void submit("Oui : " + label, {
      ...(context ?? EMPTY),
      [key]: value,
    } as ChatConstraints);
  }

  return (
    <section className="panel builder-assistant">
      <h2>Décrivez votre PC</h2>
      {turns.map((turn, index) => (
        <div key={index} className={"assistant-turn " + turn.role}>
          {turn.text.split("\n\n").map((paragraph) => (
            <p key={paragraph}>{paragraph}</p>
          ))}
          {turn.compatibility && (
            <CompatibilityResult answer={turn.compatibility} />
          )}
          {turn.note && <span className="small muted">{turn.note}</span>}
        </div>
      ))}
      {busy && (
        <p aria-live="polite" className="small muted">
          L'assistant prépare votre configuration… (jusqu'à une minute)
        </p>
      )}
      {Object.keys(suggestions).length > 0 && !busy && (
        <div className="assistant-actions" aria-label="Suggestions à confirmer">
          {(
            Object.entries(suggestions) as [keyof ChatConstraints, unknown][]
          ).map(([key, value]) => (
            <button
              key={key}
              type="button"
              className="button"
              onClick={() => confirm(key, value)}
            >
              Oui : {SUGGESTION[key](value)}
            </button>
          ))}
        </div>
      )}
      <form onSubmit={send} className="assistant-form">
        <label htmlFor="assistant-message" className="small muted">
          Par exemple : « Un PC pour jouer en 1440p à moins de 1 200 €, avec 32
          Go de RAM »
        </label>
        <textarea
          id="assistant-message"
          rows={2}
          maxLength={1000}
          value={message}
          onChange={(e) => setMessage(e.target.value)}
        />
        <div className="assistant-actions">
          <button className="button primary" disabled={busy || !message.trim()}>
            Demander
          </button>
          {context && (
            <button
              type="button"
              className="button"
              onClick={() => {
                setContext(null);
                setSuggestions({});
                setTurns([]);
              }}
            >
              Nouvelle demande
            </button>
          )}
        </div>
      </form>
      {error && <p role="alert">{error}</p>}
    </section>
  );
}
