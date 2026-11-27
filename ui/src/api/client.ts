import type { Tokens } from "../types";
const base = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/$/, "");
let tokens: Tokens | null = null;
let generation = 0;
let refreshing: Promise<void> | null = null;
export const sessionEvents = new EventTarget();
export function setTokens(value: Tokens | null) {
  tokens = value;
  generation++;
  sessionEvents.dispatchEvent(new Event("change"));
}
export function getTokens() {
  return tokens;
}
function accessOnly(value: Tokens): Tokens {
  return {
    access_token: value.access_token,
    expires_in: value.expires_in,
    token_type: value.token_type,
  };
}
function hasSessionMarker() {
  return (
    typeof document !== "undefined" &&
    document.cookie
      .split(";")
      .some((item) => item.trim() === "market_session=1")
  );
}
function clearSessionMarker() {
  if (typeof document !== "undefined")
    document.cookie = "market_session=; Max-Age=0; Path=/; SameSite=Strict";
}
export async function restoreSession() {
  if (!hasSessionMarker()) return false;
  try {
    const next = await request<Tokens>(
      "/api/auth/refresh",
      { method: "POST", body: "{}" },
      false,
    );
    setTokens(accessOnly(next));
    return true;
  } catch (error) {
    clearSessionMarker();
    throw error;
  }
}
export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public correlation?: string,
    public retryAfter?: number,
  ) {
    super(message);
  }
}
// Checkout waiting room (step 6b): under heavy demand Orders answers 429 CHECKOUT_QUEUE with Retry-After.
// The same attempt (same Idempotency-Key) is sent again after that delay, so waiting never creates a
// second order; after `attempts` tries the error is shown to the buyer.
export async function withCheckoutQueue<T>(
  send: () => Promise<T>,
  onWait: (seconds: number) => void,
  attempts = 20,
  sleep = (ms: number) => new Promise((done) => setTimeout(done, ms)),
): Promise<T> {
  for (let tried = 1; ; tried++) {
    try {
      return await send();
    } catch (e) {
      if (
        !(e instanceof ApiError) ||
        e.code !== "CHECKOUT_QUEUE" ||
        tried >= attempts
      )
        throw e;
      const seconds = Math.min(Math.max(e.retryAfter ?? 3, 1), 30);
      onWait(seconds);
      await sleep(seconds * 1000);
    }
  }
}
const messages: Record<string, string> = {
  ANALYTICS_NOT_READY:
    "Aucune version analytique complète n'est disponible. Réessayez après le traitement.",
  AUTH_UNAVAILABLE:
    "Le service d'authentification est temporairement indisponible.",
  QUARTER_NOT_MATERIALIZED:
    "Ce trimestre doit être calculé avec le script de traitement local.",
  UNAUTHENTICATED:
    "Session expirée ou identifiants incorrects. Connectez-vous.",
  RATE_LIMITED: "Trop de tentatives. Réessayez dans une minute.",
  PRODUCT_UNAVAILABLE: "Un produit n'est plus publié. Modifiez le panier.",
  IDEMPOTENCY_CONFLICT: "Cette tentative correspond à une autre commande.",
  FORBIDDEN: "Vous ne disposez pas des droits nécessaires.",
  CANCELLATION_NOT_ALLOWED:
    "Cette commande est finalisée. Contactez un administrateur pour un remboursement.",
  CHECKOUT_QUEUE:
    "Forte affluence : la file d'attente est pleine. Réessayez dans quelques instants.",
  OUT_OF_STOCK:
    "Un article est épuisé dans cet entrepôt. Modifiez le panier ou choisissez un autre entrepôt.",
  PURCHASE_LIMIT_EXCEEDED:
    "Limite d'achat par client atteinte pour un article de cette offre.",
  INVALID_LIMIT_PERIOD: "La date de fin doit suivre la date de début.",
  PROMO_CODE_INVALID: "Code promo inconnu ou désactivé.",
  PROMO_CODE_EXPIRED: "Ce code promo n'est pas valable à cette date.",
  PROMO_CODE_EXHAUSTED: "Ce code promo a atteint sa limite d'utilisations.",
  PROMO_ALREADY_USED: "Vous avez déjà utilisé ce code promo.",
  PROMO_MINIMUM_NOT_REACHED:
    "Le panier n'atteint pas le montant minimum de ce code promo.",
  PROMO_NOT_APPLICABLE:
    "Ce code promo ne s'applique à aucun article du panier.",
  PROMO_CODE_EXISTS: "Ce code existe déjà.",
  INVALID_PROMO_PERIOD: "La date de fin doit suivre la date de début.",
  INVALID_PROMO_VALUE: "Un pourcentage ne peut pas dépasser 100.",
  GRAPH_UNAVAILABLE:
    "Le graphe de compatibilité est momentanément indisponible. Réessayez.",
  INVENTORY_UNAVAILABLE: "Le stock est momentanément indisponible. Réessayez.",
  CATALOG_UNAVAILABLE:
    "Le catalogue est momentanément indisponible. Réessayez.",
  INVOICE_NOT_READY: "La facture est en cours de génération.",
  INVOICE_DOCUMENT_MISSING:
    "Aucun document n'est stocké pour cette facture (commande historique).",
  INVOICE_STORE_UNAVAILABLE:
    "Le stockage des factures est momentanément indisponible. Réessayez.",
};
/** Authenticated binary download (step 20: invoice PDF). The file is saved under `filename`. */
export async function downloadFile(path: string, filename: string) {
  let response: Response;
  try {
    response = await fetch(base + path, {
      credentials: "include",
      headers: tokens ? { Authorization: "Bearer " + tokens.access_token } : {},
      signal: AbortSignal.timeout(20000),
    });
  } catch {
    throw new ApiError(0, "NETWORK", "Connexion interrompue. Réessayez.");
  }
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}));
    const code = payload.error?.code ?? "REQUEST_FAILED";
    throw new ApiError(
      response.status,
      code,
      messages[code] ?? "Téléchargement indisponible. Réessayez.",
    );
  }
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}
export async function request<T>(
  path: string,
  options: RequestInit = {},
  auth = true,
): Promise<T> {
  const send = () =>
    fetch(base + path, {
      ...options,
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        ...(auth && tokens
          ? { Authorization: "Bearer " + tokens.access_token }
          : {}),
        ...options.headers,
      },
      signal: options.signal ?? AbortSignal.timeout(20000),
    });
  let response: Response;
  try {
    response = await send();
  } catch {
    throw new ApiError(
      0,
      "NETWORK",
      "Connexion interrompue. Le résultat est inconnu ; réessayez avec la même tentative.",
    );
  }
  if (response.status === 401 && auth && tokens) {
    if (!refreshing) {
      const epoch = generation;
      refreshing = (async () => {
        try {
          const next = await request<Tokens>(
            "/api/auth/refresh",
            { method: "POST", body: "{}" },
            false,
          );
          if (generation === epoch) setTokens(accessOnly(next));
        } catch {
          clearSessionMarker();
          if (generation === epoch) setTokens(null);
        }
      })().finally(() => {
        refreshing = null;
      });
    }
    await refreshing;
    if (tokens) response = await send();
  }
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    const code = payload.error?.code ?? "REQUEST_FAILED";
    if (response.status === 401 && auth) setTokens(null);
    const retry = Number(response.headers.get("Retry-After"));
    throw new ApiError(
      response.status,
      code,
      messages[code] ??
        payload.error?.message ??
        "Service indisponible. Réessayez.",
      payload.correlation_id,
      Number.isFinite(retry) && retry > 0 ? retry : undefined,
    );
  }
  return payload as T;
}
export async function graphql<T>(
  query: string,
  variables: Record<string, unknown> = {},
): Promise<T> {
  const result = await request<{ data: T; errors?: { message: string }[] }>(
    "/graphql",
    { method: "POST", body: JSON.stringify({ query, variables }) },
    false,
  );
  if (result.errors?.length)
    throw new ApiError(
      502,
      "GRAPHQL",
      "Catalogue temporairement indisponible. Réessayez.",
    );
  return result.data;
}
