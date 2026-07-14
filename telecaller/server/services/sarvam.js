// ─────────────────────────────────────────────────────────────
// Sarvam AI — India-first speech models. This is what makes the
// Hindi flawless (Twilio's native hi-IN STT/TTS is weak).
//   • Saarika  -> Speech-to-Text
//   • Bulbul   -> Text-to-Speech
// Docs: https://docs.sarvam.ai
// ─────────────────────────────────────────────────────────────
import { config } from "../config.js";
import { getModels } from "../models.js";

const HEADERS = () => ({ "api-subscription-key": config.sarvam.apiKey });

/**
 * Transcribe a WAV buffer of caller speech.
 * @param {Buffer} wavBuffer  16-bit PCM WAV
 * @param {string} languageCode  "unknown" (default) lets Saarika auto-detect the
 *   spoken language and return it — this is what makes the agent bilingual.
 * @returns {Promise<{transcript: string, languageCode: string}>}
 */
export async function speechToText(wavBuffer, languageCode = "unknown") {
  if (!config.sarvam.apiKey) throw new Error("SARVAM_API_KEY not configured");

  const form = new FormData();
  form.append(
    "file",
    new Blob([wavBuffer], { type: "audio/wav" }),
    "audio.wav"
  );
  form.append("model", getModels().stt);
  form.append("language_code", languageCode);

  const res = await fetch(`${config.sarvam.baseUrl}/speech-to-text`, {
    method: "POST",
    headers: HEADERS(),
    body: form,
  });

  if (!res.ok) {
    const body = await res.text();
    throw new Error(`Sarvam STT ${res.status}: ${body}`);
  }
  const data = await res.json();
  return {
    transcript: (data.transcript || "").trim(),
    languageCode: data.language_code || languageCode,
  };
}

/**
 * TTS that returns concatenated PCM16 at the requested sample rate.
 * Safer than concatenating WAV files when the reply spans multiple chunks.
 * @returns {Promise<{pcm: Int16Array, sampleRate: number}>}
 */
export async function textToSpeechPcm(text, opts = {}) {
  const { wavToPcm16 } = await import("../audio/mulaw.js");
  if (!config.sarvam.apiKey) throw new Error("SARVAM_API_KEY not configured");
  const sampleRate = opts.sampleRate || 8000;
  const languageCode = opts.languageCode || "hi-IN";
  const signal = opts.signal; // abort in-flight synthesis on barge-in

  const chunks = chunkText(text, 450);
  const pcmParts = [];
  let outRate = sampleRate;

  for (const chunk of chunks) {
    const res = await fetch(`${config.sarvam.baseUrl}/text-to-speech`, {
      method: "POST",
      headers: { ...HEADERS(), "Content-Type": "application/json" },
      signal,
      body: JSON.stringify({
        text: chunk,
        target_language_code: languageCode,
        speaker: getModels().speaker,
        model: getModels().tts,
        speech_sample_rate: sampleRate,
        enable_preprocessing: true,
        pace: config.sarvam.pace,
        // loudness is a v2-only knob — the API rejects it on Bulbul v3.
        ...(config.sarvam.loudness && !getModels().tts.startsWith("bulbul:v3")
          ? { loudness: config.sarvam.loudness }
          : {}),
      }),
    });
    if (!res.ok) {
      const body = await res.text();
      throw new Error(`Sarvam TTS ${res.status}: ${body}`);
    }
    const data = await res.json();
    for (const b64 of data.audios || []) {
      const { pcm, sampleRate: sr } = wavToPcm16(Buffer.from(b64, "base64"));
      outRate = sr;
      pcmParts.push(pcm);
    }
  }

  const total = pcmParts.reduce((n, p) => n + p.length, 0);
  const merged = new Int16Array(total);
  let off = 0;
  for (const p of pcmParts) {
    merged.set(p, off);
    off += p.length;
  }
  return { pcm: merged, sampleRate: outRate };
}

/**
 * Translate text between Indian languages using Sarvam's Mayura model.
 * @returns {Promise<string>} translated text
 */
export async function translate(text, from = "en-IN", to = "hi-IN") {
  if (!config.sarvam.apiKey) throw new Error("SARVAM_API_KEY not configured");
  const res = await fetch(`${config.sarvam.baseUrl}/translate`, {
    method: "POST",
    headers: { ...HEADERS(), "Content-Type": "application/json" },
    body: JSON.stringify({
      input: text,
      source_language_code: from,
      target_language_code: to,
      model: getModels().translate,
    }),
  });
  if (!res.ok) {
    const body = await res.text();
    throw new Error(`Sarvam translate ${res.status}: ${body}`);
  }
  const data = await res.json();
  return (data.translated_text || text).trim();
}

const DEVANAGARI = /[ऀ-ॿ]/;
const translationCache = new Map(); // memoize fixed phrases (e.g. greetings) per language

/**
 * Ensure text is in the given language before it is spoken.
 * - en-IN (or anything Latin-based): passes through untouched.
 * - hi-IN: already-Devanagari text passes through; Latin text is translated.
 * Results are cached so a fixed greeting is translated only once (no per-call
 * cold-start latency). Lets personas be written in English while speech stays
 * in the caller's language.
 */
export async function ensureLanguage(text, languageCode = "hi-IN") {
  if (!text || languageCode === "en-IN") return text;
  if (languageCode === "hi-IN" && DEVANAGARI.test(text)) return text;
  const key = `${languageCode}:${text}`;
  if (translationCache.has(key)) return translationCache.get(key);
  try {
    const out = await translate(text, "en-IN", languageCode);
    translationCache.set(key, out);
    return out;
  } catch {
    return text; // fall back to the original rather than failing the call
  }
}

/** Split text on sentence boundaries so no chunk exceeds `max` chars. */
function chunkText(text, max) {
  const clean = text.replace(/\s+/g, " ").trim();
  if (clean.length <= max) return [clean];
  const sentences = clean.split(/(?<=[।.?!])\s+/);
  const chunks = [];
  let cur = "";
  for (const s of sentences) {
    if ((cur + " " + s).trim().length > max) {
      if (cur) chunks.push(cur.trim());
      cur = s;
    } else {
      cur = (cur + " " + s).trim();
    }
  }
  if (cur) chunks.push(cur.trim());
  return chunks;
}
