import { useState } from "react";
import { checkCompatibility, verifyProof } from "../../api/market";
import type {
  CompatibilityAnswer,
  CypherProof,
  ProofVerdict,
} from "../../types";

/** Step 25: the Cypher query that proves a compatibility, its parameters and the rows Neo4j returned. */
export function ProofView({ proof }: { proof: CypherProof }) {
  const [verdict, setVerdict] = useState<ProofVerdict>();
  const [error, setError] = useState("");
  const params = JSON.stringify(proof.parameters);
  return (
    <div className="proof">
      <p className="small muted">
        Requête Cypher exécutée en lecture seule ({proof.access_mode}) — à
        rejouer dans la console Neo4j (http://localhost:7474) avec{" "}
        <code>:params {params}</code>
      </p>
      <pre>{proof.cypher}</pre>
      {proof.rows && (
        <p className="small">
          {proof.rows.length} ligne(s) renvoyée(s)
          {proof.executed_at && ` le ${proof.executed_at}`}
          {proof.rows.length > 0 && ` : ${JSON.stringify(proof.rows[0])}`}
        </p>
      )}
      {proof.rows && (
        <button
          type="button"
          className="button"
          onClick={() =>
            void verifyProof(proof)
              .then(setVerdict)
              .catch((e) => setError(e instanceof Error ? e.message : "Erreur"))
          }
        >
          Rejouer la preuve
        </button>
      )}
      {verdict && (
        <p role="status">
          {verdict.matches
            ? `Rejouée le ${verdict.executed_at} : Neo4j renvoie les mêmes lignes.`
            : `Rejouée le ${verdict.executed_at} : le résultat a changé (${verdict.rows.length} ligne(s)).`}
        </p>
      )}
      {error && <p role="alert">{error}</p>}
    </div>
  );
}

const STATUS: Record<CompatibilityAnswer["status"], string> = {
  VALIDATED: "Compatible (prouvé)",
  NOT_PROVEN: "Non prouvé",
  NO_DIRECT_RULE: "Pas de règle directe",
  UNKNOWN_PRODUCT: "Produit inconnu",
};

export function CompatibilityResult({
  answer,
}: {
  answer: CompatibilityAnswer;
}) {
  return (
    <div className={"compat compat-" + answer.status}>
      <strong>{STATUS[answer.status]}</strong>
      <p>{answer.answer}</p>
      {answer.proof && <ProofView proof={answer.proof} />}
    </div>
  );
}

/** Two product numbers -> the graph's answer, never an AI's. */
export function CompatibilityChecker({
  check = checkCompatibility,
}: {
  check?: typeof checkCompatibility;
}) {
  const [a, setA] = useState("1001");
  const [b, setB] = useState("1007");
  const [answer, setAnswer] = useState<CompatibilityAnswer>();
  const [error, setError] = useState("");
  return (
    <section className="panel builder-assistant">
      <h2>Vérifier une compatibilité</h2>
      <form
        className="assistant-actions"
        onSubmit={(event) => {
          event.preventDefault();
          setError("");
          void check(Number(a), Number(b))
            .then(setAnswer)
            .catch((e) => setError(e instanceof Error ? e.message : "Erreur"));
        }}
      >
        <label>
          Produit A
          <input
            id="compat-a"
            inputMode="numeric"
            value={a}
            onChange={(e) => setA(e.target.value)}
          />
        </label>
        <label>
          Produit B
          <input
            id="compat-b"
            inputMode="numeric"
            value={b}
            onChange={(e) => setB(e.target.value)}
          />
        </label>
        <button className="button primary">Vérifier dans Neo4j</button>
      </form>
      {answer && <CompatibilityResult answer={answer} />}
      {error && <p role="alert">{error}</p>}
    </section>
  );
}
