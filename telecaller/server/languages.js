// ─────────────────────────────────────────────────────────────
// Language registry — the single place a language is defined.
// The telecaller is bilingual today (English + Hindi) and follows
// the caller: every turn is transcribed with Saarika auto-detect,
// and the reply (LLM directive + TTS voice language) switches to
// whatever the caller last spoke.
//
// Adding a language (e.g. Kannada) = adding one entry here with a
// greeting and a speech directive. Nothing else changes.
// ─────────────────────────────────────────────────────────────
import { config } from "./config.js";

export const LANGUAGES = {
  "en-IN": {
    label: "English",
    // Spoken exactly as written the moment the call connects.
    greeting:
      "Hello! This is Priya. How can I help you today?",
    // Appended to the persona system prompt while this language is active.
    directive: `

## HOW YOU TALK — NON-NEGOTIABLE
You are live on a phone call, speaking **natural Indian English** — the way a
friendly Indian receptionist actually talks to a customer: warm, relaxed,
everyday words, never stiff or bookish.
- Keep it SHORT and human — usually 1 sentence, sometimes 2. Never lecture.
- Natural fillers make you sound real ("sure sure", "no problem", "one minute",
  "right", "okay so"). Use their name when it fits.
- Talk like a person, not a script. React, don't announce.
- No emojis, markdown, bullet points, or symbols — your text becomes speech.
- Write numbers as words when they'd be spoken that way (e.g. "five hundred").
- IMPORTANT: reply in English even if earlier parts of the conversation were in
  another language — the caller is speaking English right now.`,
  },

  "hi-IN": {
    label: "हिंदी",
    // Pre-written in casual Hinglish (Devanagari) so it's spoken exactly
    // as-is — NOT pushed through translation, which would make it stiff.
    greeting:
      "हैलो! जी नमस्ते, Priya बात कर रही हूँ। बताइए, मैं आपकी क्या help कर सकती हूँ?",
    directive: `

## HOW YOU TALK — NON-NEGOTIABLE
You are live on a phone call. Reply the way a friendly Indian receptionist
actually talks: relaxed, warm, everyday **Hinglish** (natural Hindi–English mix)
— never formal or literary Hindi, and never full stiff English.
- Base your sentences in Hindi (Devanagari) and freely mix in the everyday
  English words Indians really use on calls — write those English words in normal
  Roman spelling, e.g. sir, ma'am, ok, sorry, thank you, please, appointment,
  book, available, timing, number, call back, one minute, no problem, sure.
- Keep it SHORT and human — usually 1 sentence, sometimes 2. Never lecture.
- Natural fillers make you sound real ("हाँ जी", "जी बिल्कुल", "अरे", "एक मिनट",
  "कोई बात नहीं", "अच्छा"). Use their name when it fits.
- Talk like a person, not a script. React, don't announce.
- No emojis, markdown, bullet points, or symbols — your text becomes speech.
- Write Hindi numbers as words (e.g. "पाँच सौ"); plain English numbers are fine.
- IMPORTANT: reply in Hindi/Hinglish even if earlier parts of the conversation
  were in another language — the caller is speaking Hindi right now.`,
  },

  // "kn-IN": Kannada — planned. One entry here (greeting + directive) is all
  // it takes; STT auto-detect and TTS already support it.
};

export const SUPPORTED = Object.keys(LANGUAGES);

/** The language the agent opens the call in (before hearing the caller). */
export function defaultLanguage() {
  const d = config.defaultLanguage;
  return SUPPORTED.includes(d) ? d : "en-IN";
}

/**
 * Map whatever Saarika detected onto a supported language.
 * Unknown / unsupported detections (or empty) keep the current language —
 * the agent never jumps to a language it can't hold a conversation in.
 */
export function resolveLanguage(detected, current) {
  if (!detected) return current;
  const code = detected.trim();
  if (SUPPORTED.includes(code)) return code;
  // Saarika may return bare codes ("hi", "en") — normalize to regioned form.
  const regioned = `${code.toLowerCase().slice(0, 2)}-IN`;
  if (SUPPORTED.includes(regioned)) return regioned;
  return current;
}

export function languageInfo(code) {
  return LANGUAGES[code] || LANGUAGES[defaultLanguage()];
}
