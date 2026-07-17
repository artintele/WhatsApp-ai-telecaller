// ─────────────────────────────────────────────────────────────
// Booking helpers — pure functions for the in-call appointment
// flow, kept side-effect free so they're unit-testable:
//   • the hidden [BOOK: slot | name] token the LLM appends when the
//     caller confirms a slot — it must NEVER reach TTS,
//   • the live-availability block injected into the system prompt,
//   • the corrective note pushed into history on a 409 conflict.
// ─────────────────────────────────────────────────────────────

// Complete token: [BOOK: 2026-07-18 15:00 | Rahul]
const BOOK_TOKEN = /\[BOOK:[^\]]*\]/g;
// A token the sentence splitter cut mid-way (no closing "]" yet) — strip the
// visible half too so no fragment is ever spoken.
const BOOK_TOKEN_OPEN = /\[BOOK:[^\]]*$/;

/** Remove booking tokens (and any unterminated trailing fragment) from text bound for TTS. */
export function stripBookToken(text) {
  return String(text || "").replace(BOOK_TOKEN, "").replace(BOOK_TOKEN_OPEN, "");
}

/** Extract the first booking token: {slot, name} or null. */
export function parseBookToken(text) {
  const m = /\[BOOK:\s*([^|\]]+?)\s*(?:\|\s*([^\]]*?)\s*)?\]/.exec(String(text || ""));
  if (!m) return null;
  const slot = m[1].trim();
  if (!slot) return null;
  return { slot, name: (m[2] || "").trim() || null };
}

/** System-prompt block listing live availability (first 10 slots). "" when none. */
export function availabilityBlock(open) {
  const slots = (open || []).slice(0, 10);
  if (!slots.length) return "";
  return (
    `\n\n## LIVE APPOINTMENT AVAILABILITY\n` +
    `Open slots RIGHT NOW (offer ONLY these; never invent or promise any other time): ${slots.join(", ")}\n` +
    `When the caller clearly confirms ONE slot, say it naturally AND append the hidden token ` +
    `[BOOK: YYYY-MM-DD HH:MM | CallerName] at the very end of that reply. Never speak or mention the token.`
  );
}

/** Corrective "user" turn pushed when the booking came back 409 (slot just taken). */
export function conflictNote(open) {
  const top = (open || []).slice(0, 3);
  if (!top.length) {
    return (
      "SYSTEM NOTE (not the caller): that slot was JUST taken by someone else and no other " +
      "slots are open right now. Apologize briefly and say the team will follow up on WhatsApp with new times."
    );
  }
  return (
    "SYSTEM NOTE (not the caller): that slot was JUST taken by someone else. " +
    `Apologize briefly and offer exactly these open slots instead: ${top.join(", ")}`
  );
}
