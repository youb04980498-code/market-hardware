// Animated home page sections. Figures shown here come from the platform's own data.
import { useEffect, useRef, useState, type MouseEvent } from "react";
import { Link } from "react-router-dom";
import { ArrowRight, Play, ShieldCheck } from "lucide-react";
import { useTheme } from "../../shared/theme";
import "../../styles/landing.css";

const WORDS = ["jouer.", "créer.", "streamer.", "coder.", "vous."];
const BRANDS = [
  "AMD",
  "Intel",
  "NVIDIA",
  "Corsair",
  "Kingston",
  "MSI",
  "Fractal",
  "DeepCool",
  "Western Digital",
  "ASUS",
  "Cooler Master",
  "ADATA",
];
const STACK = [
  "Kafka",
  "Neo4j",
  "PostgreSQL",
  "MongoDB",
  "Spark",
  "Delta Lake",
  "MinIO",
  "Traefik",
  "FastAPI",
  "React",
  "Ollama",
  "Grafana",
];

function reducedMotion() {
  return (
    typeof window !== "undefined" &&
    !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches
  );
}

function useTyped() {
  const [state, setState] = useState({ w: 0, ch: 0, del: false, hold: 0 });
  useEffect(() => {
    if (reducedMotion()) {
      setState({ w: 4, ch: WORDS[4].length, del: false, hold: 0 });
      return;
    }
    const id = setInterval(() => {
      setState((s) => {
        const word = WORDS[s.w];
        if (!s.del && s.ch < word.length) return { ...s, ch: s.ch + 1 };
        if (!s.del)
          return s.hold > 18
            ? { ...s, del: true, hold: 0 }
            : { ...s, hold: s.hold + 1 };
        if (s.ch > 0) return { ...s, ch: s.ch - 1 };
        return { w: (s.w + 1) % WORDS.length, ch: 0, del: false, hold: 0 };
      });
    }, 75);
    return () => clearInterval(id);
  }, []);
  return WORDS[state.w].slice(0, state.ch);
}

function useTick(ms: number, size: number) {
  const [i, setI] = useState(0);
  useEffect(() => {
    if (reducedMotion()) return;
    const id = setInterval(() => setI((n) => (n + 1) % size), ms);
    return () => clearInterval(id);
  }, [ms, size]);
  return i;
}

function Particles({
  mouse,
}: {
  mouse: React.RefObject<{ x: number; y: number } | null>;
}) {
  const ref = useRef<HTMLCanvasElement>(null);
  const theme = useTheme((s) => s.theme);
  useEffect(() => {
    const cv = ref.current;
    const ctx = cv?.getContext?.("2d");
    if (!cv || !ctx) return;
    const css = getComputedStyle(document.documentElement);
    const colors = ["--c1", "--c2", "--c3", "--c4"].map(
      (name) => css.getPropertyValue(name).trim() || "#6f8f7f",
    );
    const size = () => {
      cv.width = cv.offsetWidth;
      cv.height = cv.offsetHeight;
    };
    size();
    const pts = Array.from({ length: 90 }, (_, i) => ({
      x: Math.random() * cv.width,
      y: Math.random() * cv.height,
      vx: (Math.random() - 0.5) * 0.5,
      vy: (Math.random() - 0.5) * 0.5,
      c: colors[i % 4],
    }));
    const still = reducedMotion();
    const link = theme === "dark" ? "200,215,208" : "30,43,47";
    let frame = 0;
    const draw = () => {
      if (cv.width !== cv.offsetWidth) size();
      ctx.clearRect(0, 0, cv.width, cv.height);
      const m = mouse.current;
      for (let a = 0; a < pts.length; a++) {
        const p = pts[a];
        if (!still) {
          p.x += p.vx;
          p.y += p.vy;
        }
        if (m) {
          const dx = m.x - p.x;
          const dy = m.y - p.y;
          if (Math.hypot(dx, dy) < 180) {
            p.x += dx * 0.012;
            p.y += dy * 0.012;
          }
        }
        if (p.x < 0 || p.x > cv.width) p.vx *= -1;
        if (p.y < 0 || p.y > cv.height) p.vy *= -1;
        for (let b = a + 1; b < pts.length; b++) {
          const q = pts[b];
          const d = Math.hypot(p.x - q.x, p.y - q.y);
          if (d < 120) {
            ctx.strokeStyle = `rgba(${link},${0.16 * (1 - d / 120)})`;
            ctx.lineWidth = 1;
            ctx.beginPath();
            ctx.moveTo(p.x, p.y);
            ctx.lineTo(q.x, q.y);
            ctx.stroke();
          }
        }
        ctx.globalAlpha = 0.55;
        ctx.fillStyle = p.c;
        ctx.beginPath();
        ctx.arc(p.x, p.y, 1.8, 0, Math.PI * 2);
        ctx.fill();
        ctx.globalAlpha = 1;
      }
      if (!still) frame = requestAnimationFrame(draw);
    };
    draw();
    return () => cancelAnimationFrame(frame);
  }, [mouse, theme]);
  return <canvas ref={ref} className="lp-particles" aria-hidden="true" />;
}

export function LandingHero() {
  const typed = useTyped();
  const mouse = useRef<{ x: number; y: number } | null>(null);
  const [pos, setPos] = useState({ x: 70, y: 30 });
  const raf = useRef(0);
  function onMove(e: MouseEvent<HTMLElement>) {
    const r = e.currentTarget.getBoundingClientRect();
    mouse.current = { x: e.clientX - r.left, y: e.clientY - r.top };
    const x = ((e.clientX - r.left) / r.width) * 100;
    const y = ((e.clientY - r.top) / r.height) * 100;
    if (!raf.current)
      raf.current = requestAnimationFrame(() => {
        raf.current = 0;
        setPos({ x, y });
      });
  }
  const tilt = {
    transform: `rotateX(${58 - (pos.y - 50) * 0.12}deg) rotateZ(${-40 + (pos.x - 50) * 0.25}deg)`,
  };
  return (
    <>
      <section className="lp-hero" onMouseMove={onMove}>
        <Particles mouse={mouse} />
        <div
          className="lp-spot"
          style={{
            background: `radial-gradient(600px circle at ${pos.x}% ${pos.y}%, color-mix(in srgb, var(--c2) 14%, transparent), transparent 60%)`,
          }}
        />
        <div className="lp-orb" />
        <div className="lp-hero-inner">
          <div className="lp-copy">
            <p className="lp-badge lp-up">
              <span className="lp-pulse" />
              Chaque compatibilité est prouvée par Neo4j
            </p>
            <h1
              className="lp-title lp-up lp-d1"
              aria-label="Le PC parfait pour vous."
            >
              <span aria-hidden="true">
                Le PC parfait
                <br />
                pour <span className="lp-grad">{typed || "​"}</span>
                <span className="lp-caret">|</span>
              </span>
            </h1>
            <p className="lp-lead lp-up lp-d2">
              Dites ce que vous voulez faire. L'assistant compose, le graphe
              vérifie, l'entrepôt réserve. Vous n'avez plus qu'à brancher.
            </p>
            <div className="lp-ctas lp-up lp-d3">
              <Link to="/pc-builder" className="lp-cta-ring">
                <span className="lp-cta">
                  Composer mon PC <ArrowRight size={18} />
                </span>
              </Link>
              <Link to="/shop" className="lp-ghost">
                <Play size={16} /> Explorer le catalogue
              </Link>
            </div>
          </div>
          <div className="lp-stage" aria-hidden="true">
            <div className="lp-stack" style={tilt}>
              <div className="lp-layer l-case" />
              <div className="lp-layer l-board" />
              <div className="lp-layer l-gpu" />
              <div className="lp-layer l-ram one" />
              <div className="lp-layer l-ram two" />
              <div className="lp-layer l-cpu" />
              <div className="lp-layer l-fan" />
            </div>
            <span className="lp-tag t-cpu">CPU · AM5</span>
            <span className="lp-tag t-gpu">GPU · PCIe 4.0</span>
            <span className="lp-tag t-mb">Carte mère · DDR5</span>
          </div>
        </div>
      </section>
      <div className="lp-band lime" aria-hidden="true">
        <div className="lp-marquee left">
          {[...BRANDS, ...BRANDS].map((b, i) => (
            <span key={i}>{b} ✦</span>
          ))}
        </div>
      </div>
      <div className="lp-band violet" aria-hidden="true">
        <div className="lp-marquee right">
          {[...STACK, ...STACK].map((b, i) => (
            <span key={i}>{b} ·</span>
          ))}
        </div>
      </div>
      <Stats />
    </>
  );
}

function Stats() {
  const ref = useRef<HTMLElement>(null);
  const [k, setK] = useState(0);
  useEffect(() => {
    const el = ref.current;
    if (!el || reducedMotion() || !("IntersectionObserver" in window)) {
      setK(1);
      return;
    }
    let frame = 0;
    const io = new IntersectionObserver(
      (entries) => {
        if (!entries[0].isIntersecting) return;
        io.disconnect();
        const t0 = performance.now();
        const step = (t: number) => {
          const p = Math.min(1, (t - t0) / 1800);
          setK(1 - Math.pow(1 - p, 3));
          if (p < 1) frame = requestAnimationFrame(step);
        };
        frame = requestAnimationFrame(step);
      },
      { threshold: 0.3 },
    );
    io.observe(el);
    return () => {
      io.disconnect();
      cancelAnimationFrame(frame);
    };
  }, []);
  const fmt = (v: number) => Math.round(v).toLocaleString("fr-FR");
  const stats = [
    { v: 1996 * k, label: "composants au catalogue", c: "var(--green)" },
    { v: 205709 * k, label: "commandes traitées", c: "var(--cyan)" },
    { v: 8 * k, label: "règles de compatibilité", c: "var(--violet)" },
    { v: 0, label: "invention sur 60 cas testés", c: "var(--pink)" },
  ];
  return (
    <section ref={ref} className="lp-stats" aria-label="Chiffres clés">
      {stats.map((s) => (
        <div className="lp-tilt lp-stat" key={s.label}>
          <p style={{ color: s.c }}>{fmt(s.v)}</p>
          <span>{s.label}</span>
        </div>
      ))}
    </section>
  );
}

const NODES: Record<string, [number, number, string]> = {
  CPU: [300, 60, "CPU"],
  COOLER: [90, 90, "Ventirad"],
  MOTHERBOARD: [300, 210, "Carte mère"],
  RAM: [510, 110, "RAM"],
  SSD: [510, 320, "SSD"],
  CASE: [300, 385, "Boîtier"],
  GPU: [90, 320, "GPU"],
  PSU: [90, 200, "Alim"],
};
const RULES: [string, string, string][] = [
  ["CPU_MOTHERBOARD_COMPATIBLE", "CPU", "MOTHERBOARD"],
  ["CPU_COOLER_COMPATIBLE", "CPU", "COOLER"],
  ["MOTHERBOARD_RAM_COMPATIBLE", "MOTHERBOARD", "RAM"],
  ["MOTHERBOARD_CASE_COMPATIBLE", "MOTHERBOARD", "CASE"],
  ["MOTHERBOARD_STORAGE_COMPATIBLE", "MOTHERBOARD", "SSD"],
  ["GPU_CASE_COMPATIBLE", "GPU", "CASE"],
  ["GPU_PSU_CONNECTORS_COMPATIBLE", "GPU", "PSU"],
  ["COOLER_CASE_COMPATIBLE", "COOLER", "CASE"],
];
const FLOW = [
  [
    "market.orders.v1",
    "Commande créée",
    "Le stock est réservé dans l'entrepôt choisi.",
  ],
  [
    "market.payments.v1",
    "Paiement accepté",
    "Le paiement simulé est confirmé.",
  ],
  ["invoice.ready", "Facture PDF", "Numérotée, rangée dans MinIO."],
  ["e-mail", "Confirmation envoyée", "Avec la facture en pièce jointe."],
  [
    "market.logistics.v1",
    "Expédition",
    "Suivi étape par étape jusqu'à la livraison.",
  ],
];

export function LandingStory() {
  const edge = useTick(1100, RULES.length);
  const chat = useTick(1300, 8);
  const flow = useTick(1100, FLOW.length);
  const still = reducedMotion();
  const step = still ? 7 : chat;
  const active = RULES[edge];
  return (
    <>
      <section className="lp-section lp-split lp-reveal">
        <div className="lp-split-text">
          <p className="lp-kicker cyan">GRAPHE DE COMPATIBILITÉ · EN DIRECT</p>
          <h2 className="lp-h2">
            8 règles.
            <br />
            Vérifiées une par une.
          </h2>
          <div className="lp-rule">
            <span>Règle en cours</span>
            <p key={active[0]} className="lp-pop mono">
              {active[0]}
            </p>
            <div className="lp-dots">
              {RULES.map((r, i) => (
                <i
                  key={r[0]}
                  className={i === edge ? "on" : i < edge ? "done" : ""}
                />
              ))}
            </div>
          </div>
        </div>
        <svg
          className="lp-graph"
          viewBox="0 0 600 440"
          role="img"
          aria-label="Graphe des composants reliés par les 8 règles de compatibilité"
        >
          {RULES.map(([name, a, b], i) => (
            <line
              key={name}
              x1={NODES[a][0]}
              y1={NODES[a][1]}
              x2={NODES[b][0]}
              y2={NODES[b][1]}
              className={i === edge ? "on" : i < edge ? "done" : ""}
            />
          ))}
          {Object.entries(NODES).map(([key, [x, y, label]]) => {
            const on = key === active[1] || key === active[2];
            return (
              <g key={key} className={on ? "on" : ""}>
                <circle cx={x} cy={y} r={on ? 30 : 24} />
                <text x={x} y={y + 52} textAnchor="middle">
                  {label}
                </text>
              </g>
            );
          })}
        </svg>
      </section>

      <section className="lp-section lp-reveal">
        <div className="lp-ring-box">
          <div className="lp-chat-box">
            <div className="lp-split-text">
              <p className="lp-kicker pink">ASSISTANT · RÉPOND EN DIRECT</p>
              <h2 className="lp-h2">
                Parlez-lui comme
                <br />à un vendeur.
              </h2>
              <p className="lp-muted">
                Il comprend le budget, l'usage, les marques à éviter. Ce qu'il
                n'est pas sûr d'avoir compris, il vous le demande.
              </p>
              <Link to="/pc-builder" className="lp-link">
                Essayer l'assistant <ArrowRight size={16} />
              </Link>
            </div>
            <div className="lp-chat" aria-live="off">
              {step >= 1 && (
                <div className="lp-pop lp-msg me">
                  Un PC gaming à 1 200 € pour Cyberpunk, surtout pas Intel
                </div>
              )}
              {step === 2 && (
                <div className="lp-pop lp-typing" aria-hidden="true">
                  <i />
                  <i />
                  <i />
                </div>
              )}
              {step >= 3 && (
                <div className="lp-pop lp-msg bot">
                  C'est noté : <strong>1 200 €</strong>, jeu, sans Intel. Voici
                  une configuration AMD, vérifiée règle par règle.
                </div>
              )}
              {step >= 4 && (
                <div className="lp-pop lp-chips">
                  <span className="v">Ryzen 7 7800X3D</span>
                  <span className="p">Radeon RX 7600</span>
                  <span className="c">MSI B650M PRO</span>
                </div>
              )}
              {step >= 5 && (
                <pre className="lp-pop lp-code">
                  <b>MATCH</b> (a)-[r:COMPATIBLE]-&gt;(b){"\n"}
                  <b>WHERE</b> r.validation_status = 'RULE_VALIDATED'{"\n"}
                  <em>
                    <ShieldCheck size={13} /> 8 / 8 règles respectées
                  </em>
                </pre>
              )}
            </div>
          </div>
        </div>
      </section>

      <section className="lp-section lp-reveal">
        <p className="lp-kicker">DERRIÈRE LE BOUTON « COMMANDER »</p>
        <h2 className="lp-h2">Tout s'enchaîne, tout seul.</h2>
        <ol className="lp-flow">
          {FLOW.map(([topic, title, text], i) => (
            <li key={topic} className={i === flow ? "on" : ""}>
              <span className="mono">{topic}</span>
              <strong>{title}</strong>
              <p>{text}</p>
            </li>
          ))}
        </ol>
      </section>

      <section className="lp-final lp-reveal">
        <div className="lp-orbit one" aria-hidden="true" />
        <div className="lp-orbit two" aria-hidden="true" />
        <h2>
          Prêt à <span className="lp-grad">monter le vôtre</span> ?
        </h2>
        <Link to="/pc-builder" className="lp-cta big">
          Lancer le PC Builder <ArrowRight size={20} />
        </Link>
      </section>
    </>
  );
}
