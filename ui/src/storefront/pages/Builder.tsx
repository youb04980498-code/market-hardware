import { useState, type FormEvent } from "react";
import { Cpu, ShieldCheck, Sparkles } from "lucide-react";
import { Link, useNavigate } from "react-router-dom";
import { request } from "../../api/client";
import { useAuth } from "../../auth/session";
import { money } from "../../shared/utils";
import "./builder.css";

type Constraints = {
  budget_cents: number;
  usage: "gaming" | "creation" | "office";
  requirements: {
    min_ram_gb: number;
    min_storage_gb: number;
    ram_kits: number;
    storage_units: number;
    gpu_required: boolean;
  };
  preferences: { cpu_brand: "AMD" | "Intel" | null };
  fees_cents: number;
  explain: boolean;
};
type Result = {
  status: string;
  items: {
    productId: number;
    name: string;
    category: string;
    quantity: number;
    priceCents: number;
  }[];
  total_cents?: number;
  remaining_cents?: number;
  reasons?: string[];
  next_steps?: string[];
  stock_checked_at: string;
  compatibility_checks?: { rule: string; status: string; evidence: unknown }[];
  explanation?: { available: boolean; text?: string };
  optimality_proven?: boolean;
};
const initial: Constraints = {
  budget_cents: 120000,
  usage: "gaming",
  requirements: {
    min_ram_gb: 16,
    min_storage_gb: 500,
    ram_kits: 1,
    storage_units: 1,
    gpu_required: true,
  },
  preferences: { cpu_brand: null },
  fees_cents: 0,
  explain: true,
};
export default function Builder() {
  const { user, loading } = useAuth();
  const navigate = useNavigate();
  const [form, setForm] = useState(initial);
  const [message, setMessage] = useState("");
  const [proposal, setProposal] = useState<Constraints | null>(null);
  const [result, setResult] = useState<Result | null>(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  function edit(next: Constraints) {
    setForm(next);
    setResult(null);
    setError("");
  }
  async function run(event: FormEvent) {
    event.preventDefault();
    if (!user) {
      navigate("/login?redirect=%2Fpc-builder");
      return;
    }
    setBusy("build");
    setError("");
    setResult(null);
    try {
      setResult(
        await request<Result>("/api/ai/builds", {
          method: "POST",
          body: JSON.stringify(form),
          signal: AbortSignal.timeout(95000),
        }),
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : "Service indisponible.");
    } finally {
      setBusy("");
    }
  }
  async function interpret() {
    setBusy("chat");
    setError("");
    setProposal(null);
    try {
      const parsed = await request<{ constraints: Constraints }>(
        "/api/ai/chat",
        {
          method: "POST",
          body: JSON.stringify({ message }),
          signal: AbortSignal.timeout(45000),
        },
      );
      setProposal(parsed.constraints);
    } catch {
      setError(
        "Le modèle gratuit est indisponible ou votre budget est ambigu. Utilisez le formulaire ci-dessous.",
      );
    } finally {
      setBusy("");
    }
  }
  const req = (
    key: keyof Constraints["requirements"],
    value: number | boolean,
  ) => edit({ ...form, requirements: { ...form.requirements, [key]: value } });
  return (
    <div className="container page pc-solver">
      <p className="eyebrow">CONFIGURATEUR PC · CATALOGUE PUBLIÉ</p>
      <div className="solver-heading">
        <Cpu size={40} aria-hidden="true" />
        <div>
          <h1>Votre prochain PC, pièce par pièce.</h1>
          <p>
            Un budget précis. Des composants disponibles. Des preuves de
            compatibilité.
          </p>
        </div>
      </div>
      <p className="solver-notice">
        <ShieldCheck size={20} aria-hidden="true" /> Le solveur vérifie les
        contraintes. Le modèle explique les résultats. Aucune réservation ni
        commande n’est créée.
      </p>
      {!loading && !user && (
        <p className="panel">
          Connectez-vous pour consulter le stock et calculer une configuration.{" "}
          <Link to="/login?redirect=%2Fpc-builder">Se connecter</Link>
        </p>
      )}
      <div className="solver-layout">
        <form className="panel solver-form" onSubmit={run}>
          <h2>Votre configuration</h2>
          <label>
            Budget total (€)
            <input
              required
              type="number"
              min="1"
              max="1000000"
              step="0.01"
              value={form.budget_cents / 100}
              onChange={(e) =>
                edit({
                  ...form,
                  budget_cents: Math.round(Number(e.target.value) * 100),
                })
              }
            />
          </label>
          <label>
            Usage
            <select
              value={form.usage}
              onChange={(e) =>
                edit({ ...form, usage: e.target.value as Constraints["usage"] })
              }
            >
              <option value="gaming">Gaming</option>
              <option value="creation">Création</option>
              <option value="office">Bureautique</option>
            </select>
          </label>
          <div className="solver-grid">
            <label>
              RAM minimum (Go)
              <input
                required
                type="number"
                min="1"
                max="1024"
                value={form.requirements.min_ram_gb}
                onChange={(e) => req("min_ram_gb", Number(e.target.value))}
              />
            </label>
            <label>
              Stockage minimum (Go)
              <input
                required
                type="number"
                min="1"
                max="100000"
                value={form.requirements.min_storage_gb}
                onChange={(e) => req("min_storage_gb", Number(e.target.value))}
              />
            </label>
            <label>
              Kits mémoire
              <input
                required
                type="number"
                min="1"
                max="4"
                value={form.requirements.ram_kits}
                onChange={(e) => req("ram_kits", Number(e.target.value))}
              />
            </label>
            <label>
              Disques identiques
              <input
                required
                type="number"
                min="1"
                max="8"
                value={form.requirements.storage_units}
                onChange={(e) => req("storage_units", Number(e.target.value))}
              />
            </label>
          </div>
          <label>
            Processeur
            <select
              value={form.preferences.cpu_brand ?? ""}
              onChange={(e) =>
                edit({
                  ...form,
                  preferences: {
                    cpu_brand: (e.target.value ||
                      null) as Constraints["preferences"]["cpu_brand"],
                  },
                })
              }
            >
              <option value="">Sans préférence</option>
              <option>AMD</option>
              <option>Intel</option>
            </select>
          </label>
          <label>
            Frais réservés hors composants (€)
            <input
              required
              type="number"
              min="0"
              max="10000"
              step="0.01"
              value={form.fees_cents / 100}
              onChange={(e) =>
                edit({
                  ...form,
                  fees_cents: Math.round(Number(e.target.value) * 100),
                })
              }
            />
          </label>
          <label className="solver-check">
            <input
              type="checkbox"
              checked={form.requirements.gpu_required}
              onChange={(e) => req("gpu_required", e.target.checked)}
            />{" "}
            Carte graphique dédiée requise
          </label>
          <label className="solver-check">
            <input
              type="checkbox"
              checked={form.explain}
              onChange={(e) => edit({ ...form, explain: e.target.checked })}
            />{" "}
            Explication facultative via OpenRouter (modèle gratuit)
          </label>
          <p className="solver-muted">
            Recherche au coût minimum selon vos exigences. Aucun objectif de
            FPS. OS et périphériques exclus, sauf frais explicites.
          </p>
          <button className="button primary" disabled={loading || !!busy}>
            {busy === "build"
              ? "Vérification des composants…"
              : loading
                ? "Restauration de la session..."
                : !user
                  ? "Se connecter pour calculer"
                  : "Calculer mon PC"}
          </button>
        </form>
        <div className="solver-results" aria-busy={!!busy}>
          <section className="panel">
            <h2>
              <Sparkles size={20} aria-hidden="true" /> Décrivez votre projet
            </h2>
            <label>
              Votre demande
              <textarea
                maxLength={1000}
                value={message}
                onChange={(e) => {
                  setMessage(e.target.value);
                  setProposal(null);
                }}
                placeholder="Un PC gaming à 1 200 €, 32 Go de RAM et 1 To de stockage"
              />
            </label>
            <p className="solver-muted">
              Ce texte est envoyé à OpenRouter. N’incluez aucune donnée
              personnelle. Confirmez les paramètres proposés avant le calcul.
            </p>
            <button
              type="button"
              disabled={!user || !!busy || !message.trim()}
              onClick={() => void interpret()}
            >
              {busy === "chat" ? "Interprétation…" : "Proposer des paramètres"}
            </button>
            {proposal && (
              <div className="solver-proposal">
                <h3>Proposition à confirmer</h3>
                <pre>{JSON.stringify(proposal, null, 2)}</pre>
                <button
                  type="button"
                  onClick={() => {
                    edit(proposal);
                    setProposal(null);
                  }}
                >
                  Appliquer au formulaire pour vérification
                </button>
              </div>
            )}
          </section>
          {error && (
            <p role="alert" className="panel">
              {error}
            </p>
          )}
          {busy && (
            <p role="status">
              {busy === "build"
                ? "Lecture du catalogue, du stock et des preuves techniques…"
                : "Interprétation de votre demande…"}
            </p>
          )}
          {!result && !busy && (
            <section className="panel">
              <h2>Chaque pièce doit avoir sa preuve.</h2>
              <p>
                Processeur, carte mère, mémoire, stockage, refroidissement,
                boîtier, alimentation et GPU si demandé. Une information
                critique manquante bloque la validation.
              </p>
            </section>
          )}
          {result && (
            <section className="panel" aria-live="polite">
              <h2>
                {result.status === "ready"
                  ? "Configuration vérifiée"
                  : result.status === "no_feasible_build"
                    ? "Aucune configuration vérifiable"
                    : result.status === "requote_required"
                      ? "Le catalogue a changé : relancez le calcul"
                      : "Limite de recherche atteinte"}
              </h2>
              {result.status === "ready" ? (
                <>
                  <p className="solver-total">
                    {money(result.total_cents!)}{" "}
                    <small>· reste {money(result.remaining_cents!)}</small>
                  </p>
                  <ul className="solver-bom">
                    {result.items.map((p) => (
                      <li key={p.productId}>
                        <span className="solver-muted">
                          {p.category} · ×{p.quantity}
                        </span>
                        <Link to={`/products/${p.productId}`}>{p.name}</Link>
                        <strong>{money(p.priceCents * p.quantity)}</strong>
                      </li>
                    ))}
                  </ul>
                  <p>
                    {result.optimality_proven
                      ? "Coût minimum prouvé dans le catalogue consulté."
                      : "Recherche bornée : minimum global non prouvé."}
                  </p>
                  <details>
                    <summary>Preuves de compatibilité</summary>
                    <ul>
                      {result.compatibility_checks?.map((c) => (
                        <li key={c.rule}>
                          {c.status} · {c.rule}
                          <pre>{JSON.stringify(c.evidence, null, 2)}</pre>
                        </li>
                      ))}
                    </ul>
                  </details>
                  {result.explanation?.available ? (
                    <p>{result.explanation.text}</p>
                  ) : (
                    <p>
                      Explication IA indisponible ; le résultat du solveur reste
                      indépendant.
                    </p>
                  )}
                </>
              ) : (
                <>
                  <p>
                    Les contraintes ne peuvent pas toutes être prouvées avec les
                    données publiées. Aucune compatibilité inconnue n’est
                    présumée valide.
                  </p>
                  <ul>
                    {result.reasons?.map((r) => (
                      <li key={r}>
                        <code>{r}</code>
                      </li>
                    ))}
                  </ul>
                  <p>
                    Les attributs critiques doivent être complétés et approuvés
                    dans UnoPim avant republication. Un budget insuffisant
                    nécessite de revoir vos contraintes.
                  </p>
                </>
              )}
              <p className="solver-muted">
                Stock vérifié :{" "}
                {new Date(result.stock_checked_at).toLocaleString("fr-FR")}.
                Disponibilité agrégée ; aucun entrepôt choisi. Le panier
                revalide les prix et le stock.
              </p>
            </section>
          )}
        </div>
      </div>
    </div>
  );
}
