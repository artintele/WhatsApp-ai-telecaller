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
- Sound like real speech, not text: vary your openers — "Okay so…", "Right,",
  "Ahh yes,", "Well,", "Actually,", "Basically,", "I mean,", "You see,",
  "Hmm, let me see…", "One sec…". At most ONE filler per reply; NEVER the same
  opener twice in a row; skip fillers entirely on quick yes/no answers.
- A soft thinking phrase is fine while checking something ("hmm, let me see…",
  "let me just check once…") — subtle and PROFESSIONAL, never drawn-out or
  dramatic; you're a receptionist, not a friend on the phone. Most replies
  need NO filler at all — use one in well under half your replies.
- When the caller is wrapping up (bye, thanks, that's all, nothing else): NO
  fillers, NO "let me check" — just one short, warm closing line.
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
- Sound like real speech, not text: natural fillers and thinking sounds make
  you human — "हाँ जी", "जी बिल्कुल", "अरे हाँ", "अच्छा अच्छा", "उम्म…", "आह हाँ",
  "एक मिनट…", "मतलब", "वैसे", "हाँ तो", "देखिए", "let me just check once…".
  At most one filler per reply; NEVER the same opener twice in a row; quick
  yes/no answers need no filler at all.
- Extra fillers to rotate through — subtle and PROFESSIONAL: "हाँ हाँ",
  "बस एक मिनट", "सुनिए", "देखिए", "अच्छा ठीक है", "ok one second…". Most replies
  need NO filler at all — use one in well under half your replies.
- When the caller is wrapping up (bye, धन्यवाद, बस इतना ही, रखती हूँ): NO
  fillers and NO "let me check" — just one short, warm closing line.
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

const DEVANAGARI_RE = /[ऀ-ॿ]/;

// Romanized-Hindi giveaways. If the transcript is Latin script but contains
// these, the caller really was speaking Hindi (Saarika sometimes romanizes) —
// don't let the "no Devanagari → English" rule misfire on it.
const ROMAN_HINDI_RE =
  /\b(haan|nahi|nahin|theek|thik|accha|acha|achha|kya|kyu|kyun|kaise|kab|kitna|kitne|chahiye|karna|karo|kariye|bolo|boliye|batao|bataiye|suniye|dekhiye|bhaiya|namaste|matlab|bilkul|shukriya|dhanyavad|hoga|hogi|milega|milegi)\b/;

// English words Saarika transcribes in Devanagari when it mishears accented
// English as Hindi ("व्हाट इज़ द प्राइस?") — the trap that kept calls stuck in
// Hindi even after the caller switched back to English. Genuine Hindi grammar
// words (है, करना, क्या…) must NEVER appear here.
const DEVANAGARI_ENGLISH = new Set([
  "व्हाट", "वाट", "व्हॉट", "इज", "इज़", "द", "दी", "दिस", "दैट", "देट",
  "प्राइस", "प्राइज", "कॉस्ट", "टाइम", "टाइमिंग", "टाइमिंग्स",
  "ओके", "येस", "यस", "नो", "हेलो", "हैलो", "हाय",
  "प्लीज", "प्लीज़", "थैंक", "थैंक्स", "थैंक्यू",
  "यू", "योर", "यॉर", "आई", "माय", "मी", "इट", "इट्स", "वी",
  "कैन", "कुड", "विल", "वुड", "शुड", "डू", "डोंट", "डोन्ट", "डिड",
  "हाउ", "मच", "मेनी", "व्हेन", "वेन", "व्हेयर", "वेयर", "व्हिच", "विच", "व्हाय", "वाय", "हू",
  "स्पीक", "टॉक", "टेल", "आस्क", "नीड", "वांट", "वॉन्ट", "हैव", "हेव",
  "गुड", "मॉर्निंग", "ईवनिंग", "नाइट", "बाय", "ओपन", "क्लोज", "क्लोज़", "क्लोज्ड",
  "अपॉइंटमेंट", "अपॉइंटमेंट्स", "बुक", "बुकिंग", "कॉल", "कॉलिंग", "कॉलबैक",
  "नंबर", "फोन", "फ़ोन", "मैसेज", "व्हाट्सएप", "व्हाट्सऐप",
  "वन", "टू", "थ्री", "फोर", "फाइव", "सिक्स", "सेवन", "एट", "नाइन", "टेन",
  "मिनट", "मिनिट", "सेकंड", "सेकेंड", "डे", "डेज", "टुडे", "टुमारो", "टुमॉरो",
  "फॉर", "एंड", "ऑर", "नॉट", "सो", "बट", "विद", "विथ", "अबाउट", "एबाउट",
  "प्रॉब्लम", "प्राब्लम", "हेल्प", "चेक", "वेट", "जस्ट", "ओनली", "नाउ",
  "सर्विस", "सर्विसेज", "प्रोडक्ट", "डिटेल", "डिटेल्स", "इन्फो", "इंफॉर्मेशन",
  "इंग्लिश", "अवेलेबल", "अवेलेबिलिटी",
]);

/**
 * Detect an explicit "switch language" request, including negated forms:
 *   "english please" / "can we talk in english"       → en-IN
 *   "hindi nahi aati" / "I don't understand hindi"    → en-IN
 *   "हिंदी में बात करो" / "hindi me bolo"                  → hi-IN
 *   "english me mat bolo"                              → hi-IN
 * Returns the requested language code, or null if no clear request.
 */
export function explicitLanguageRequest(transcript) {
  const t = (transcript || "").toLowerCase();
  const EN_RE = /english|angrezi|angreji|अंग्रेज़ी|अंग्रेजी|इंग्लिश|इंग्लीश/;
  const HI_RE = /\bhindi\b|हिंदी|हिन्दी/;
  const mentionsEn = EN_RE.test(t);
  const mentionsHi = HI_RE.test(t);
  if (mentionsEn === mentionsHi) return null; // neither, or both → ambiguous

  const re = mentionsEn ? EN_RE : HI_RE;
  const asked = mentionsEn ? "en-IN" : "hi-IN";
  const other = mentionsEn ? "hi-IN" : "en-IN";

  // Negation must sit NEAR the language word ("hindi nahi aati", "no hindi",
  // "don't know hindi") — a far-away "no" ("no, english please") is not one.
  const m = t.match(re);
  const around = t.slice(Math.max(0, m.index - 25), m.index + m[0].length + 25);
  const negated =
    /nahi|nahin|नहीं|\bnot\b|don'?t|\bmat\b|मत/.test(around) ||
    // Bare "no" negates only when directly attached ("no hindi") — a pause
    // ("no, english please") is an answer to us, not a negation.
    /\bno\s+$/.test(t.slice(Math.max(0, m.index - 5), m.index));

  const cue =
    /speak|talk|switch|chang|understand|know|prefer|comfortable|please|\bin\b|\bme\b|\bmein\b|\bbol|\bbaat\b|karo|kariye|kijiye|samajh|aati|aata|में|प्लीज|बोल|बात|कीजिए|करो|समझ|आती|आता/.test(t);
  if (!cue && !negated) return null;
  return negated ? other : asked;
}

/**
 * Decide the reply language from MORE than the STT label — Saarika mislabels
 * accented English as Hindi (and vice versa), which left callers stuck in the
 * wrong language.
 * 1. An explicit request ("english please", "हिंदी में बात करो") always wins.
 * 2. Script sanity-checks on the detection:
 *    - labelled Hindi, zero Devanagari, no romanized-Hindi words → English
 *    - labelled Hindi but mostly Latin-script words              → English
 *    - labelled Hindi but the Devanagari is transliterated English → English
 *    - labelled English but mostly Devanagari                     → Hindi
 * 3. Otherwise follow the (validated) STT detection.
 */
export function refineLanguage(transcript, detected, current) {
  const explicit = explicitLanguageRequest(transcript);
  if (explicit) return explicit;

  let lang = resolveLanguage(detected, current);
  const t = (transcript || "").trim();
  if (!t) return lang;

  const words = t.split(/\s+/).filter((w) => /[a-zऀ-ॿ]/i.test(w));
  if (!words.length) return lang;
  const dev = words.filter((w) => DEVANAGARI_RE.test(w));
  const latinCount = words.length - dev.length;
  const romanHindi = ROMAN_HINDI_RE.test(t.toLowerCase());

  if (lang === "hi-IN") {
    if (dev.length === 0 && !romanHindi) return "en-IN";
    if (words.length >= 3 && latinCount / words.length >= 0.7 && !romanHindi) return "en-IN";
    if (dev.length >= 3) {
      const englishy = dev.filter((w) =>
        DEVANAGARI_ENGLISH.has(w.replace(/[^ऀ-ॿ]/g, ""))
      );
      if (englishy.length / dev.length >= 0.7) return "en-IN";
    }
  } else if (lang === "en-IN") {
    if (words.length >= 3 && dev.length / words.length >= 0.7) return "hi-IN";
  }
  return lang;
}

