// ─────────────────────────────────────────────────────────────
// Context-aware filler selection — the "which filler, when" brain.
//
// A human receptionist doesn't stall randomly: she ACKS a statement
// ("okay okay"), THINKS on an open question ("hmm, let me see…"), and
// CHECKS when asked for a fact she'd have to look up ("one sec, let me
// just check once"). This module classifies the caller's last turn and
// picks a filler of the matching kind — with a recency memory so the
// same clip never plays twice in a row, and a small drift chance so the
// pattern itself never becomes robotic.
// ─────────────────────────────────────────────────────────────

/**
 * The canned clips, each tagged with the conversational move it fits:
 *  - ack   → caller stated something / gave info; acknowledge, don't stall
 *  - think → open question or opinion; a human thinking sound
 *  - check → a fact to look up (price/timing/slot); "let me check" stalls
 */
export const FILLERS = [
  // acks
  { text: "Okay.", cat: "ack" },
  { text: "Sure.", cat: "ack" },
  { text: "Okay okay.", cat: "ack" },
  { text: "Ahh yes.", cat: "ack" },
  { text: "Right.", cat: "ack" },
  { text: "Right right.", cat: "ack" },
  { text: "Yes yes.", cat: "ack" },
  { text: "Got it.", cat: "ack" },
  { text: "Ahh, okay okay.", cat: "ack" },
  // thinking sounds — always attached to words; a bare "Umm…"/"Ahh…" clip
  // reads as unprofessional (or worse) over the phone, so none of those.
  { text: "Umm, one second.", cat: "think" },
  { text: "Hmm, let me see.", cat: "think" },
  { text: "Ahh, one minute.", cat: "think" },
  { text: "Ahh, one min.", cat: "think" },
  { text: "Hmm… just a moment.", cat: "think" },
  { text: "Well… let me see.", cat: "think" },
  { text: "Hmm, good question… one second.", cat: "think" },
  // look-it-up stalls
  { text: "Okay, let me check.", cat: "check" },
  { text: "Sure, one moment.", cat: "check" },
  { text: "Right, let me see.", cat: "check" },
  { text: "Let me check that for you.", cat: "check" },
  { text: "Got it, one sec.", cat: "check" },
  { text: "Let me just check once.", cat: "check" },
  { text: "Okay so, let me see.", cat: "check" },
  { text: "Well, let me check.", cat: "check" },
  { text: "Actually, one moment.", cat: "check" },
  { text: "One minute, let me just check.", cat: "check" },
  { text: "Just a second.", cat: "check" },
  { text: "Just give me a second.", cat: "check" },
  { text: "One second, please.", cat: "check" },
  { text: "Hold on, let me check.", cat: "check" },
  { text: "Wait, let me see.", cat: "check" },
  { text: "Actually, wait… let me just check once.", cat: "check" },
  { text: "Let me have a look, one second.", cat: "check" },
  { text: "You know what, let me check once.", cat: "check" },
  { text: "Let me quickly check, one minute.", cat: "check" },
  { text: "So, umm… let me check that.", cat: "check" },
  { text: "Okay wait, let me just confirm.", cat: "check" },
  { text: "Let me see… one minute.", cat: "check" },
];

// How long to wait for the real reply before bridging with a clip.
// An ack can land fast (it's a reaction); a "let me check" should feel
// like she actually turned to look something up.
export const FILLER_DELAYS = { ack: 600, think: 750, check: 850 };

// Even an eligible slow turn only gets a clip this often — a receptionist
// doesn't narrate every pause. (Dialed down by user feedback.)
export const FILLER_PROBABILITY = 0.5;

// Things a caller asks that a receptionist would LOOK UP → "check".
const CHECK_RE =
  /price|cost|rate|charge|fee|kitna|kitne|कितना|कितने|कीमत|दाम|timing|time|समय|kab\b|कब|when|available|availability|slot|appointment|book|schedule|address|kahan|कहाँ|कहां|where|open|close|खुल|बंद|deliver|discount|offer|details|confirm/;

// Anything question-shaped that isn't a lookup → "think".
const QUESTION_RE =
  /\?|^(what|why|how|when|where|which|who|can|could|do|does|is|are|will|would|should|kya|kaise|kyun|kyu|kaun|kab|kahan|batao|bataiye)\b|क्या|कैसे|क्यों|कौन|बता|समझा/;

/** Classify the caller's last turn into the filler category it deserves. */
export function classifyTurn(text) {
  const t = (text || "").toLowerCase();
  if (CHECK_RE.test(t)) return "check";
  if (QUESTION_RE.test(t)) return "think";
  return "ack";
}

// A touch of humanity: occasionally answer a category with its softer
// neighbour so the mapping itself never becomes a detectable pattern.
const NEIGHBOR = { check: "think", think: "ack", ack: "think" };
const DRIFT_P = 0.25;

/**
 * Pick a filler index for the given category, avoiding recently played
 * clips. `rand` is injectable for tests.
 */
export function pickFiller(cat, recent = [], rand = Math.random) {
  const target = rand() < DRIFT_P ? NEIGHBOR[cat] || cat : cat;
  const fresh = (c) =>
    FILLERS.map((f, i) => ({ f, i })).filter(
      ({ f, i }) => (!c || f.cat === c) && !recent.includes(i)
    );
  let pool = fresh(target);
  if (!pool.length) pool = fresh(null); // category exhausted by recency
  if (!pool.length) pool = FILLERS.map((f, i) => ({ f, i }));
  return pool[Math.floor(rand() * pool.length)].i;
}

// Caller turns that must get a direct answer, never a stall ("Sure, one
// moment" in reply to "bye" sounds absurd).
const NO_FILLER_FIRST_WORDS = new Set([
  "hello", "hi", "hey", "namaste", "namaskar", "yes", "no", "okay", "ok",
  "yeah", "yup", "thanks", "thank", "bye", "goodbye", "hmm", "haan", "ji",
  "accha", "acha", "theek",
]);

/** Should this turn get a stall clip at all? */
export function fillerEligible(lastUserText, userTurns) {
  if (userTurns <= 1) return false; // never stall the opening exchange
  const lower = (lastUserText || "").toLowerCase();
  // Goodbyes/closures in either language must get a direct answer — a canned
  // "let me check" in reply to "goodbye" instantly breaks the illusion.
  if (/bye|thank|see you|that'?s all|that'?s it|nothing else|no more|good night|take care|gotta go|have to go|talk (to you )?later|call (you )?later|hang up|i'?m done|chalo|धन्यवाद|शुक्रिया|अलविदा|बाय|बस इतना|और कुछ नहीं|रखती हूँ|रखता हूँ/.test(lower)) return false;
  // More Hindi ways a caller wraps up a call — same rule, direct answer only.
  if (/फिर बात|बाद में बात|मिलते हैं|शुभ रात्रि|चलता हूँ|चलती हूँ|रखो|काटो|फोन रख/.test(lower)) return false;
  const words = lower.split(/\s+/).filter(Boolean);
  if (words.length < 3) return false; // trivial turn — answer directly
  if (NO_FILLER_FIRST_WORDS.has(words[0].replace(/[.,!?:;।]+$/, ""))) return false;
  return true;
}
