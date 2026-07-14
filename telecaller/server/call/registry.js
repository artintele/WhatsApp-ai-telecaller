// ─────────────────────────────────────────────────────────────
// In-memory call registry — the join point between the Voice
// Bridge API (which places calls on behalf of the WhatsApp agent)
// and the live media stream (which knows what was actually said).
//
// Keyed both ways:
//   request_id -> entry   (idempotency: WA retries get the same answer)
//   call_sid   -> entry   (Twilio status callbacks + media stream lookup)
//
// Single-process demo scope; entries are garbage-collected after
// MAX_AGE_MS so a lost status callback can't leak memory forever.
// ─────────────────────────────────────────────────────────────

const MAX_AGE_MS = 2 * 60 * 60 * 1000; // 2h

const byRequestId = new Map();
const byCallSid = new Map();

function gc() {
  const now = Date.now();
  for (const [k, e] of byRequestId) if (now - e.createdAt > MAX_AGE_MS) byRequestId.delete(k);
  for (const [k, e] of byCallSid) if (now - e.createdAt > MAX_AGE_MS) byCallSid.delete(k);
}
setInterval(gc, 10 * 60 * 1000).unref?.();

/**
 * Register a bridge-initiated (or inbound) call.
 * @returns the stored entry
 */
export function registerCall({
  requestId = null,
  callSid = null,
  orgId,
  phone,
  direction = "outbound",
  purpose = null,
  context = {},
  callbackUrl = null,
  startLanguage = null,
}) {
  const entry = {
    requestId,
    callSid,
    orgId,
    phone,
    direction,
    purpose,
    context,
    callbackUrl,
    startLanguage,
    createdAt: Date.now(),
    answeredBy: null,       // Twilio AMD result, set by the status callback
    transcript: null,       // [{role, text}] attached when the stream ends
    language: null,         // language the call ended in
    completed: false,       // call.completed already sent (idempotent send)
    response: null,         // response returned to WA (replayed on retry)
  };
  if (requestId) byRequestId.set(requestId, entry);
  if (callSid) byCallSid.set(callSid, entry);
  return entry;
}

/** Attach the Twilio CallSid once the call is created. */
export function bindCallSid(entry, callSid) {
  entry.callSid = callSid;
  byCallSid.set(callSid, entry);
}

export function findByRequestId(requestId) {
  return byRequestId.get(requestId) || null;
}

export function findByCallSid(callSid) {
  return byCallSid.get(callSid) || null;
}

/** The media stream ended — keep what was said for the disposition pass. */
export function attachTranscript(callSid, transcript, language) {
  const entry = byCallSid.get(callSid);
  if (!entry) return null;
  entry.transcript = transcript;
  entry.language = language;
  return entry;
}

/** Mark the completion event as sent; returns false if it already was. */
export function markCompleted(entry) {
  if (entry.completed) return false;
  entry.completed = true;
  return true;
}

/** Test hook. */
export function _clear() {
  byRequestId.clear();
  byCallSid.clear();
}
