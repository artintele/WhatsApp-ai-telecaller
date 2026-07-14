import dotenv from "dotenv";
dotenv.config();

function required(name) {
  const v = process.env[name];
  if (!v || v.trim() === "" || v.includes("your_") || v.includes("xxx")) {
    return null;
  }
  return v.trim();
}

export const config = {
  port: parseInt(process.env.PORT || "3000", 10),
  publicUrl: (process.env.PUBLIC_URL || "").trim().replace(/\/$/, ""),

  // Language the agent greets in before it has heard the caller.
  // After the first caller turn, the agent follows the caller's language.
  defaultLanguage: (process.env.DEFAULT_LANGUAGE || "en-IN").trim(),

  // ── Voice Bridge (WhatsApp agent ↔ this telecaller) ──
  // See whatsapp-agent/docs/VOICE_BRIDGE_CONTRACT.md. All optional: without
  // them the bridge endpoints reject requests and events are not sent.
  bridge: {
    // Bearer token the WhatsApp agent must present on POST /calls, /callbacks.
    apiKey: required("VOICE_AGENT_API_KEY"),
    // HMAC key used to sign call.completed events posted back to WhatsApp.
    webhookSecret: required("VOICE_WEBHOOK_SECRET"),
    // Default events URL (per-call callback_url in the request overrides it).
    webhookUrl: (process.env.VOICE_WEBHOOK_URL || "").trim(),
    orgId: (process.env.VOICE_ORG_ID || "org-demo").trim(),
  },

  sarvam: {
    apiKey: required("SARVAM_API_KEY"),
    sttModel: process.env.SARVAM_STT_MODEL || "saarika:v2.5",
    // v3 voices are dramatically more natural than v2 on a phone line.
    ttsModel: process.env.SARVAM_TTS_MODEL || "bulbul:v3",
    speaker: process.env.SARVAM_TTS_SPEAKER || "priya",
    // Slightly brisk pace reads as human on calls (0.3–3.0; 1.0 = neutral).
    pace: Math.min(3, Math.max(0.3, parseFloat(process.env.TTS_PACE || "1.15"))),
    // Optional loudness boost (0.1–3.0); unset = API default.
    loudness: process.env.TTS_LOUDNESS ? parseFloat(process.env.TTS_LOUDNESS) : null,
    baseUrl: "https://api.sarvam.ai",
  },

  gemini: {
    apiKey: required("GEMINI_API_KEY"),
    model: process.env.GEMINI_MODEL || "gemini-2.5-flash",
    baseUrl: "https://generativelanguage.googleapis.com/v1beta",
  },

  twilio: {
    accountSid: required("TWILIO_ACCOUNT_SID"),
    authToken: required("TWILIO_AUTH_TOKEN"),
    phoneNumber: required("TWILIO_PHONE_NUMBER"),
  },
};

/** Report which integrations are configured (used by the /api/health endpoint). */
export function integrationStatus() {
  return {
    sarvam: Boolean(config.sarvam.apiKey),
    gemini: Boolean(config.gemini.apiKey),
    twilio: Boolean(
      config.twilio.accountSid &&
        config.twilio.authToken &&
        config.twilio.phoneNumber
    ),
    publicUrl: Boolean(config.publicUrl),
    bridge: Boolean(config.bridge.apiKey && config.bridge.webhookSecret),
  };
}
