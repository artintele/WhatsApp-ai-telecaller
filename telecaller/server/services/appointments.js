// ─────────────────────────────────────────────────────────────
// Appointments — thin client for the WhatsApp agent's booking API:
//   GET  /api/demo/appointments/open           -> { open: ["YYYY-MM-DD HH:MM", …] }
//   POST /api/appointments/book (X-Demo-Key)   -> 200 {ok:true} | 409 {ok:false, open:[…]}
// Availability is best-effort: ANY error degrades to "no live slots"
// instead of breaking the call, and every request is capped at 2s so a
// slow WhatsApp agent can never stall the voice pipeline.
// ─────────────────────────────────────────────────────────────

const TIMEOUT_MS = 2000;

// Read env at call time (not import time) so tests and .env reloads apply.
function baseUrl() {
  return (process.env.APPOINTMENTS_BASE_URL || "http://localhost:8000").replace(/\/$/, "");
}
function demoKey() {
  return process.env.DEMO_API_KEY || "demo-key";
}

/**
 * Fetch the currently open slots. Returns [] on ANY failure (timeout,
 * network, non-2xx, bad JSON) — the call simply runs without live availability.
 * @returns {Promise<string[]>} ["YYYY-MM-DD HH:MM", …]
 */
export async function fetchOpenSlots({ fetchImpl = fetch } = {}) {
  try {
    const res = await fetchImpl(`${baseUrl()}/api/demo/appointments/open`, {
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
    if (!res.ok) return [];
    const data = await res.json();
    return Array.isArray(data?.open) ? data.open.filter((s) => typeof s === "string") : [];
  } catch {
    return [];
  }
}

/**
 * Book one slot for real. 200 -> {ok:true}. 409 (someone else just took it)
 * -> {ok:false, open:[…fresh availability]}. Any other failure -> {ok:false, open:[]}.
 * @param {{slot:string, phone:string, name?:string}} params
 */
export async function bookSlot({ slot, phone, name }, { fetchImpl = fetch } = {}) {
  try {
    const res = await fetchImpl(`${baseUrl()}/api/appointments/book`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Demo-Key": demoKey(),
      },
      body: JSON.stringify({ slot, phone, ...(name ? { name } : {}), via: "call" }),
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
    if (res.ok) return { ok: true };
    let data = null;
    try {
      data = await res.json();
    } catch {}
    return { ok: false, open: Array.isArray(data?.open) ? data.open : [] };
  } catch {
    return { ok: false, open: [] };
  }
}
