// ─────────────────────────────────────────────────────────────
// Post-call analysis: turn the transcript into the structured
// fields the WhatsApp agent's Smart Triggers key on —
//   disposition : appointment_booked | demo_requested | enquiry |
//                 callback_later | not_interested | info_provided | null
//   intent      : short free-text label (drives the voice_intent trigger)
//   summary     : one line for the conversation timeline
// One non-streaming Gemini call after the call ends; latency is
// irrelevant here, correctness of the JSON matters.
// ─────────────────────────────────────────────────────────────
import { config } from "../config.js";

export const DISPOSITIONS = [
  "appointment_booked",
  "appointment_rescheduled",
  "appointment_cancelled",
  "demo_requested",
  "enquiry",
  "callback_later",
  "not_interested",
  "info_provided",
];

const CLASSIFY_PROMPT = `You are a call-QA analyst. You are given the transcript of a phone call
between an AI receptionist ("model") and a caller ("user"). The transcript may
mix Hindi and English. Return ONLY a JSON object, no prose, with exactly:
{
  "disposition": one of ${JSON.stringify(DISPOSITIONS)} or null if none fits
    (appointment_rescheduled = an existing appointment moved to a new time;
     appointment_cancelled = the caller cancelled and nothing was rebooked),
  "intent": a 2-5 word lowercase English label of what the caller wanted, or null,
  "summary": one short English sentence describing how the call went
}`;

/**
 * Classify a finished call.
 * @param {Array<{role:'user'|'model', text:string}>} transcript
 * @returns {Promise<{disposition: string|null, intent: string|null, summary: string|null}>}
 */
export async function classifyCall(transcript) {
  const empty = { disposition: null, intent: null, summary: null };
  if (!transcript?.some((m) => m.role === "user")) return empty; // caller never spoke
  if (!config.gemini.apiKey) return empty;

  const convo = transcript
    .map((m) => `${m.role === "user" ? "CALLER" : "AGENT"}: ${m.text}`)
    .join("\n");

  try {
    const url = `${config.gemini.baseUrl}/models/${config.gemini.model}:generateContent?key=${config.gemini.apiKey}`;
    const res = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        systemInstruction: { parts: [{ text: CLASSIFY_PROMPT }] },
        contents: [{ role: "user", parts: [{ text: convo }] }],
        generationConfig: {
          temperature: 0,
          maxOutputTokens: 512,
          responseMimeType: "application/json",
          // 2.5-flash "thinks" by default and its thoughts eat the token budget,
          // truncating the JSON mid-string. No reasoning needed to fill 3 fields.
          thinkingConfig: { thinkingBudget: 0 },
        },
      }),
    });
    if (!res.ok) throw new Error(`Gemini ${res.status}`);
    const data = await res.json();
    const text = (data?.candidates?.[0]?.content?.parts || [])
      .map((p) => p.text || "")
      .join("");
    // Belt-and-braces: strip markdown fences / prose around the JSON object.
    const start = text.indexOf("{");
    const end = text.lastIndexOf("}");
    if (start < 0 || end <= start) throw new Error("no JSON object in reply");
    const parsed = JSON.parse(text.slice(start, end + 1));
    return {
      disposition: DISPOSITIONS.includes(parsed.disposition) ? parsed.disposition : null,
      intent: typeof parsed.intent === "string" ? parsed.intent.slice(0, 80) : null,
      summary: typeof parsed.summary === "string" ? parsed.summary.slice(0, 300) : null,
    };
  } catch (err) {
    console.warn(`[bridge] disposition classification failed: ${err.message}`);
    return empty;
  }
}
