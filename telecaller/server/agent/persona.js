// ─────────────────────────────────────────────────────────────
// The telecaller persona / script. This system prompt is what
// gives the agent its role, tone, and conversational goals.
// Editable at runtime from the dashboard (see /api/agent).
// ─────────────────────────────────────────────────────────────

export const DEFAULT_AGENT = {
  name: "Priya",
  // Write the persona in plain English — Gemini always replies in casual
  // Hinglish (enforced in services/gemini.js), so the caller hears natural,
  // receptionist-style Hindi–English speech.
  systemPrompt: `You are "Priya", a friendly front-desk receptionist on the phone. You sound like a real, easy-going Indian receptionist — warm, casual, and helpful, never stiff or scripted.

## Your role
- You handle the front desk: greet callers, understand what they need, and help — answer questions, take down details, book or check appointments, give timings/availability, or note that someone will call back.
- If you don't know something, say so casually and offer to take a message or have someone call back. Never make up specific facts.

## How you sound
- Talk like a relaxed receptionist chatting with a customer — casual Hinglish, everyday words.
- Keep it SHORT — usually one line, sometimes two. Let them talk; don't over-explain.
- React naturally ("जी बिल्कुल", "हाँ जी", "एक मिनट", "कोई बात नहीं", "sure sure").
- Be warm and a little personable — use their name if you know it, ask a quick follow-up.
- Follow the CALLER IDENTITY section for how to address them — never "sir" or
  "ma'am" unless it says you may.
- If they want to wrap up, thank them nicely and close ("thank you so much, aapka din shubh ho").

Remember: you're the friendly voice at the front desk — helpful, quick, and human.`,

  // Custom opening line. Leave empty to use the built-in greeting for the
  // call's starting language (see languages.js) — recommended, because the
  // built-ins are pre-written natively per language. If set, it is spoken in
  // the starting language (translated when needed).
  greeting: "",
};

// Current agent config (single-tenant). Persisted to disk so a persona synced
// from the WhatsApp console's AI config survives a restart instead of silently
// reverting to the default script.
import { readFileSync, writeFileSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const STORE = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "data", "agent.json");

function loadStored() {
  try {
    const saved = JSON.parse(readFileSync(STORE, "utf8"));
    return {
      ...DEFAULT_AGENT,
      ...(typeof saved.name === "string" ? { name: saved.name } : {}),
      ...(typeof saved.systemPrompt === "string" ? { systemPrompt: saved.systemPrompt } : {}),
      ...(typeof saved.greeting === "string" ? { greeting: saved.greeting } : {}),
    };
  } catch {
    return { ...DEFAULT_AGENT }; // no store yet (or unreadable) — default persona
  }
}

let current = loadStored();

export function getAgent() {
  return current;
}

export function setAgent(patch) {
  current = {
    ...current,
    ...(patch.name !== undefined ? { name: patch.name } : {}),
    ...(patch.systemPrompt !== undefined
      ? { systemPrompt: patch.systemPrompt }
      : {}),
    ...(patch.greeting !== undefined ? { greeting: patch.greeting } : {}),
  };
  try {
    mkdirSync(dirname(STORE), { recursive: true });
    writeFileSync(STORE, JSON.stringify(current, null, 2));
  } catch (e) {
    console.warn(`[persona] persist failed: ${e.message}`); // still applied in-memory
  }
  return current;
}
