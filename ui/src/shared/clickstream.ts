// Storefront clickstream (step 8, ADR 0017): product views, cart changes and checkouts, sent in small batches to
// POST /api/analytics/events. Best effort by design: analytics never slows down or breaks shopping, so errors
// are swallowed. No personal data: a random session id (renewed after 30 min of inactivity); the server adds the
// account id from the access token when the shopper is signed in.
import { getTokens } from "../api/client";

export type ClickType =
  | "product_view"
  | "cart_add"
  | "cart_remove"
  | "checkout_start"
  | "checkout_complete";
export interface ClickFields {
  product_id?: number;
  quantity?: number;
  unit_price_cents?: number;
  order_id?: number;
}
interface ClickEvent extends ClickFields {
  event_id: string;
  event_type: ClickType;
  session_id: string;
  occurred_at: string;
}

const ENDPOINT =
  (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/$/, "") +
  "/api/analytics/events";
const SESSION_KEY = "market-click-session";
const IDLE_MS = 30 * 60 * 1000;
const BATCH = 20;
const queue: ClickEvent[] = [];
let timer: ReturnType<typeof setTimeout> | undefined;

/** Current session id; a new one after 30 minutes without activity (same rule as the Spark session window). */
export function sessionId(now = Date.now()): string {
  let current: { id: string; last: number } | null = null;
  try {
    current = JSON.parse(sessionStorage.getItem(SESSION_KEY) ?? "null");
  } catch {
    current = null;
  }
  const id =
    current && now - current.last < IDLE_MS ? current.id : crypto.randomUUID();
  try {
    sessionStorage.setItem(SESSION_KEY, JSON.stringify({ id, last: now }));
  } catch {
    // private browsing: the id lives for this page only
  }
  return id;
}

export function track(event_type: ClickType, fields: ClickFields = {}) {
  queue.push({
    event_id: crypto.randomUUID(),
    event_type,
    session_id: sessionId(),
    occurred_at: new Date().toISOString(),
    ...fields,
  });
  if (queue.length >= BATCH) void flush();
  else if (!timer) timer = setTimeout(() => void flush(), 5000);
}

/** Sends the pending events; `beacon` is used when the page is being left (no auth header possible). */
export async function flush(beacon = false) {
  clearTimeout(timer);
  timer = undefined;
  while (queue.length) {
    const events = queue.splice(0, 50);
    const body = JSON.stringify({ events });
    try {
      if (beacon && navigator.sendBeacon) {
        navigator.sendBeacon(
          ENDPOINT,
          new Blob([body], { type: "application/json" }),
        );
        continue;
      }
      const token = getTokens()?.access_token;
      await fetch(ENDPOINT, {
        method: "POST",
        keepalive: true,
        headers: {
          "Content-Type": "application/json",
          ...(token ? { Authorization: "Bearer " + token } : {}),
        },
        body,
      });
    } catch {
      // best effort: a lost batch only affects analytics
    }
  }
}

if (typeof window !== "undefined") {
  window.addEventListener("pagehide", () => void flush(true));
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden") void flush(true);
  });
}

/** Test helper. */
export function pending() {
  return queue;
}
