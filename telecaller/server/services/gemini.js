// ─────────────────────────────────────────────────────────────
// Google Gemini — the conversational brain of the telecaller.
// Uses the REST generateContent endpoint (no SDK needed on Node 18+).
// ─────────────────────────────────────────────────────────────
import { config } from "../config.js";
import { languageInfo, defaultLanguage } from "../languages.js";

// The per-language speech directive (how the agent talks — Hinglish vs natural
// Indian English) lives in languages.js and is appended to every system prompt
// for the language the caller is currently speaking.

/**
 * Generate the agent's next reply.
 * @param {object} params
 * @param {string} params.systemPrompt  persona / script (any language; may be English)
 * @param {Array<{role:'user'|'model', text:string}>} params.history
 * @param {string} [params.language]  active language (e.g. "hi-IN", "en-IN")
 * @returns {Promise<string>} reply text in the active language
 */
export async function generateReply({ systemPrompt, history, language }) {
  if (!config.gemini.apiKey) throw new Error("GEMINI_API_KEY not configured");

  const lang = language || defaultLanguage();
  const effectivePrompt = (systemPrompt || "") + languageInfo(lang).directive;

  const contents = history.map((m) => ({
    role: m.role,
    parts: [{ text: m.text }],
  }));

  const url = `${config.gemini.baseUrl}/models/${config.gemini.model}:generateContent?key=${config.gemini.apiKey}`;

  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      systemInstruction: { parts: [{ text: effectivePrompt }] },
      contents,
      generationConfig: {
        temperature: 0.85, // a bit higher for a looser, more casual tone
        maxOutputTokens: 120, // short, snappy receptionist replies (lower latency)
        topP: 0.95,
        // Disable "thinking" — a chatty receptionist doesn't need to reason
        // before answering, and it adds ~1.5s before the first token.
        thinkingConfig: { thinkingBudget: 0 },
      },
      safetySettings: [
        "HARM_CATEGORY_HARASSMENT",
        "HARM_CATEGORY_HATE_SPEECH",
        "HARM_CATEGORY_SEXUALLY_EXPLICIT",
        "HARM_CATEGORY_DANGEROUS_CONTENT",
      ].map((category) => ({ category, threshold: "BLOCK_ONLY_HIGH" })),
    }),
  });

  if (!res.ok) {
    const body = await res.text();
    throw new Error(`Gemini ${res.status}: ${body}`);
  }

  const data = await res.json();
  const parts = data?.candidates?.[0]?.content?.parts || [];
  const text = parts.map((p) => p.text || "").join(" ").trim();
  if (!text) {
    // Fallback if the model returns nothing (e.g. safety block)
    return lang === "hi-IN"
      ? "माफ़ कीजिए, मैं आपकी बात ठीक से समझ नहीं पाई। क्या आप दोबारा बता सकते हैं?"
      : "Sorry, I didn't quite catch that. Could you say it again, please?";
  }
  return text;
}

/**
 * Streaming variant: yields text deltas as Gemini generates them, so the caller
 * can start synthesizing/speaking the first sentence while the rest is still
 * being written. This is the single biggest cut to perceived response latency.
 * @param {object} params
 * @param {string} params.systemPrompt
 * @param {Array<{role,text}>} params.history
 * @param {AbortSignal} [params.signal]  abort to stop generation (barge-in)
 * @returns {AsyncGenerator<string>} text deltas
 */
export async function* generateReplyStream({ systemPrompt, history, language, signal }) {
  if (!config.gemini.apiKey) throw new Error("GEMINI_API_KEY not configured");

  const lang = language || defaultLanguage();
  const effectivePrompt = (systemPrompt || "") + languageInfo(lang).directive;
  const contents = history.map((m) => ({ role: m.role, parts: [{ text: m.text }] }));
  const url = `${config.gemini.baseUrl}/models/${config.gemini.model}:streamGenerateContent?alt=sse&key=${config.gemini.apiKey}`;

  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    signal,
    body: JSON.stringify({
      systemInstruction: { parts: [{ text: effectivePrompt }] },
      contents,
      generationConfig: {
        temperature: 0.85,
        maxOutputTokens: 120,
        topP: 0.95,
        thinkingConfig: { thinkingBudget: 0 }, // no pre-answer "thinking" delay
      },
      safetySettings: [
        "HARM_CATEGORY_HARASSMENT",
        "HARM_CATEGORY_HATE_SPEECH",
        "HARM_CATEGORY_SEXUALLY_EXPLICIT",
        "HARM_CATEGORY_DANGEROUS_CONTENT",
      ].map((category) => ({ category, threshold: "BLOCK_ONLY_HIGH" })),
    }),
  });

  if (!res.ok || !res.body) {
    const body = res.body ? await res.text() : "no stream body";
    throw new Error(`Gemini stream ${res.status}: ${body}`);
  }

  // Server-Sent Events: lines of "data: {json}\n\n".
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    let nl;
    while ((nl = buf.indexOf("\n")) >= 0) {
      const line = buf.slice(0, nl).trim();
      buf = buf.slice(nl + 1);
      if (!line.startsWith("data:")) continue;
      const json = line.slice(5).trim();
      if (!json || json === "[DONE]") continue;
      try {
        const data = JSON.parse(json);
        const text = (data?.candidates?.[0]?.content?.parts || [])
          .map((p) => p.text || "")
          .join("");
        if (text) yield text;
      } catch {
        // partial/non-JSON keep-alive line — ignore
      }
    }
  }
}
