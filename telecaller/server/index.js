// ─────────────────────────────────────────────────────────────
// AI Telecaller (Hindi) — server entry point.
//   HTTP  : dashboard, REST API, Twilio TwiML webhook, browser demo
//   WS    : /media  (Twilio Media Streams real-time audio)
// ─────────────────────────────────────────────────────────────
import express from "express";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import http from "node:http";
import { WebSocketServer } from "ws";

import { config, integrationStatus } from "./config.js";
import { getAgent, setAgent } from "./agent/persona.js";
import {
  AVAILABLE_MODELS,
  getModels,
  setModels,
  currentSpeakerOptions,
} from "./models.js";
import { placeCall, buildStreamTwiml } from "./services/twilio.js";
import { speechToText, textToSpeechPcm, ensureLanguage } from "./services/sarvam.js";
import { defaultLanguage, refineLanguage, languageInfo, SUPPORTED } from "./languages.js";
import { generateReply } from "./services/gemini.js";
import { pcm16ToWav } from "./audio/mulaw.js";
import { handleMediaStream } from "./call/mediaStream.js";
import { callBus } from "./call/bus.js";
import { bridgeRouter, registerInbound, finalizeInbound, CALL_PURPOSES } from "./bridge/api.js";
import { attachTranscript, findByCallSid, registerCall, bindCallSid } from "./call/registry.js";

const __dirname = dirname(fileURLToPath(import.meta.url));
const app = express();
app.use(express.json({ limit: "15mb" }));
app.use(express.urlencoded({ extended: false }));
app.use(express.static(join(__dirname, "..", "public")));

// CORS: the WhatsApp operator console embeds this service's UI as its
// "AI Telecaller" page and calls the API cross-origin (console :5173/:8000 ->
// telecaller :3000). Reflecting the Origin keeps localhost + LAN + docker
// hostnames working; the bridge endpoints stay Bearer-protected regardless.
app.use((req, res, next) => {
  const origin = req.headers.origin;
  if (origin) {
    res.header("Access-Control-Allow-Origin", origin);
    res.header("Vary", "Origin");
    res.header("Access-Control-Allow-Methods", "GET,POST,OPTIONS");
    res.header("Access-Control-Allow-Headers", "Content-Type, Authorization");
  }
  if (req.method === "OPTIONS") return res.sendStatus(204);
  next();
});

// ── Health / integration status ──
app.get("/api/health", (_req, res) => {
  res.json({ ok: true, integrations: integrationStatus() });
});

// ── Voice Bridge: /calls, /callbacks (Bearer) + /twilio/status ──
app.use(bridgeRouter());

// ── Sarvam model versions (view / switch live from dashboard) ──
app.get("/api/models", (_req, res) => {
  res.json({
    available: AVAILABLE_MODELS,
    speakerOptions: currentSpeakerOptions(),
    current: getModels(),
  });
});
app.post("/api/models", (req, res) => {
  const current = setModels(req.body || {});
  res.json({
    available: AVAILABLE_MODELS,
    speakerOptions: currentSpeakerOptions(),
    current,
  });
});

// ── Agent persona (view / edit from dashboard) ──
app.get("/api/agent", (_req, res) => res.json(getAgent()));
app.post("/api/agent", (req, res) => {
  const updated = setAgent(req.body || {});
  res.json(updated);
});

// ── Place an outbound phone call ──
app.post("/api/call", async (req, res) => {
  try {
    const to = (req.body?.to || "").trim();
    if (!/^\+\d{8,15}$/.test(to)) {
      return res
        .status(400)
        .json({ error: "Provide a valid E.164 number, e.g. +9198XXXXXXXX" });
    }
    // Optional purpose: shapes the agent's opening (same effect as a
    // bridge-placed call) and makes the outcome reportable to WhatsApp.
    const purpose = (req.body?.purpose || "").trim() || null;
    if (purpose && !CALL_PURPOSES.includes(purpose)) {
      return res.status(400).json({ error: `purpose must be one of ${CALL_PURPOSES.join(", ")}` });
    }
    const entry = registerCall({
      orgId: config.bridge.orgId,
      phone: to,
      direction: "outbound",
      purpose,
      startLanguage: defaultLanguage(),
    });
    const statusCallback = config.publicUrl ? `${config.publicUrl}/twilio/status` : undefined;
    const result = await placeCall(to, { statusCallback });
    bindCallSid(entry, result.sid);
    res.json({ ok: true, purpose, ...result });
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

// ── Twilio webhook: return TwiML that connects audio to /media WS ──
const twimlHandler = (req, res) => {
  try {
    // Inbound calls get registered here so they're reported to WhatsApp too
    // (outbound bridge calls were already registered by POST /calls).
    registerInbound({ ...req.query, ...req.body });
    res.type("text/xml").send(buildStreamTwiml(req));
  } catch (err) {
    res.status(500).send(err.message);
  }
};
app.post("/twiml", twimlHandler);
app.get("/twiml", twimlHandler);

// ── Browser demo: full bilingual pipeline without a real phone call ──
// Body: { audioBase64: <wav>, history: [{role,text}], language?: "en-IN"|"hi-IN" }
// The response carries the (possibly switched) active language back to the client.
app.post("/api/web-demo", async (req, res) => {
  try {
    const { audioBase64, history = [] } = req.body || {};
    let language = SUPPORTED.includes(req.body?.language)
      ? req.body.language
      : defaultLanguage();
    if (!audioBase64) return res.status(400).json({ error: "audioBase64 required" });

    const wav = Buffer.from(audioBase64, "base64");
    const { transcript, languageCode } = await speechToText(wav); // auto-detect
    language = refineLanguage(transcript, languageCode, language);
    if (!transcript) {
      return res.json({ transcript: "", reply: "", audioBase64: null, history, language });
    }

    const newHistory = [...history, { role: "user", text: transcript }];
    const reply = await generateReply({
      systemPrompt: getAgent().systemPrompt,
      history: newHistory,
      language,
    });
    newHistory.push({ role: "model", text: reply });

    const { pcm, sampleRate } = await textToSpeechPcm(reply, {
      sampleRate: 22050,
      languageCode: language,
    });
    const outWav = pcm16ToWav(pcm, sampleRate);

    res.json({
      transcript,
      reply,
      audioBase64: outWav.toString("base64"),
      history: newHistory,
      language,
    });
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

// ── Browser demo: the opening greeting (agent speaks first) ──
app.get("/api/web-demo/greeting", async (_req, res) => {
  try {
    const agent = getAgent();
    const language = defaultLanguage();
    const greeting = agent.greeting
      ? await ensureLanguage(agent.greeting, language)
      : languageInfo(language).greeting;
    const { pcm, sampleRate } = await textToSpeechPcm(greeting, {
      sampleRate: 22050,
      languageCode: language,
    });
    const outWav = pcm16ToWav(pcm, sampleRate);
    res.json({
      reply: greeting,
      audioBase64: outWav.toString("base64"),
      history: [{ role: "model", text: greeting }],
      language,
    });
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

// ── Live call events (Server-Sent Events for the dashboard) ──
app.get("/api/events", (req, res) => {
  res.set({
    "Content-Type": "text/event-stream",
    "Cache-Control": "no-cache",
    Connection: "keep-alive",
  });
  res.flushHeaders?.();
  const send = (evt) => res.write(`data: ${JSON.stringify(evt)}\n\n`);
  callBus.on("event", send);
  const ping = setInterval(() => res.write(": ping\n\n"), 15000);
  req.on("close", () => {
    clearInterval(ping);
    callBus.off("event", send);
  });
});

// ── HTTP + WebSocket server ──
const server = http.createServer(app);
const wss = new WebSocketServer({ noServer: true });

const mediaOptions = {
  // Bridge-placed calls carry purpose/context + starting language.
  lookup: findByCallSid,
  // When the stream ends, keep the transcript for the disposition pass; for
  // inbound calls (no Twilio status callback) this is also the finish line.
  onCallEnded: ({ callSid, history, language }) => {
    if (!callSid) return;
    attachTranscript(callSid, history, language);
    finalizeInbound(callSid).catch((e) =>
      console.error(`[bridge] inbound finalize failed: ${e.message}`)
    );
  },
};

server.on("upgrade", (req, socket, head) => {
  if (req.url === "/media") {
    wss.handleUpgrade(req, socket, head, (ws) => handleMediaStream(ws, mediaOptions));
  } else {
    socket.destroy();
  }
});

server.listen(config.port, () => {
  const s = integrationStatus();
  console.log(`\n🎙️  AI Telecaller (English + Hindi) running on http://localhost:${config.port}`);
  console.log(`   Greets in: ${defaultLanguage()} — then follows the caller's language`);
  console.log("   Integrations:");
  console.log(`     Sarvam (STT/TTS): ${s.sarvam ? "✅" : "❌ missing SARVAM_API_KEY"}`);
  console.log(`     Gemini (brain)  : ${s.gemini ? "✅" : "❌ missing GEMINI_API_KEY"}`);
  console.log(`     Twilio (calls)  : ${s.twilio ? "✅" : "❌ missing Twilio creds"}`);
  console.log(`     Public URL      : ${s.publicUrl ? config.publicUrl : "❌ set PUBLIC_URL for phone calls"}`);
  console.log(`     WhatsApp bridge : ${s.bridge ? "✅ /calls + /callbacks live" : "❌ set VOICE_AGENT_API_KEY + VOICE_WEBHOOK_SECRET"}`);
  console.log("");

  // Pre-warm a custom greeting's translation so the first call has no
  // cold-start delay (built-in greetings need no translation).
  if (s.sarvam && getAgent().greeting) {
    ensureLanguage(getAgent().greeting, defaultLanguage())
      .then((g) => console.log(`   Greeting pre-warmed: "${g}"\n`))
      .catch(() => {});
  }
});
