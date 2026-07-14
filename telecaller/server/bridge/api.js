// ─────────────────────────────────────────────────────────────
// Voice Bridge — the server side of VOICE_BRIDGE_CONTRACT.md.
// The WhatsApp agent's HttpVoiceAgent client calls:
//   POST /calls      → place an outbound AI call now
//   POST /callbacks  → schedule a call for preferred_time (or now)
// Both are Bearer-authenticated with VOICE_AGENT_API_KEY and
// idempotent on request_id (a retry replays the original answer).
//
// Twilio reports call lifecycle to POST /twilio/status; on a final
// status we classify the transcript and post a signed
// call.completed event back to the WhatsApp agent.
// ─────────────────────────────────────────────────────────────
import crypto from "node:crypto";
import express from "express";
import { config } from "../config.js";
import { placeCall } from "../services/twilio.js";
import { SUPPORTED, defaultLanguage } from "../languages.js";
import {
  registerCall,
  bindCallSid,
  findByRequestId,
  findByCallSid,
  markCompleted,
} from "../call/registry.js";
import { sendVoiceEvent } from "./events.js";
import { classifyCall } from "./disposition.js";
import { emitStatus } from "../call/bus.js";

// Purposes the WhatsApp side may ask for (mirrors its CALL_PURPOSES).
export const CALL_PURPOSES = [
  "sales_demo",
  "education_enquiry",
  "appointment_confirm",
  "support_callback",
  "nurture",
];

const E164 = /^\+\d{8,15}$/;

/** Constant-time Bearer check against VOICE_AGENT_API_KEY. */
export function checkBearer(header) {
  const expected = config.bridge.apiKey;
  if (!expected) return false;
  const m = /^Bearer\s+(.+)$/.exec(header || "");
  if (!m) return false;
  const got = Buffer.from(m[1]);
  const want = Buffer.from(expected);
  return got.length === want.length && crypto.timingSafeEqual(got, want);
}

function requireBearer(req, res, next) {
  if (!config.bridge.apiKey) {
    return res.status(503).json({ error: "bridge not configured (VOICE_AGENT_API_KEY unset)" });
  }
  if (!checkBearer(req.headers.authorization)) {
    return res.status(401).json({ error: "invalid bearer token" });
  }
  next();
}

/** Validate the shared shape of /calls and /callbacks requests. */
function validateRequest(body) {
  if (!body || typeof body !== "object") return "body must be a JSON object";
  if (!String(body.request_id || "").trim()) return "request_id is required";
  if (!E164.test(String(body.phone || ""))) return "phone must be E.164, e.g. +9198…";
  return null;
}

/** The starting language for a bridged call (context.language wins, if supported). */
function startLanguageFor(context) {
  const requested = context?.language || context?.fields?.language;
  return SUPPORTED.includes(requested) ? requested : defaultLanguage();
}

async function launchCall(entry) {
  const statusCallback = config.publicUrl
    ? `${config.publicUrl}/twilio/status`
    : undefined;
  const result = await placeCall(entry.phone, { statusCallback });
  bindCallSid(entry, result.sid);
  emitStatus(
    "bridge",
    `Bridge call ${result.sid} → ${entry.phone} (purpose: ${entry.purpose || "n/a"})`
  );
  return result;
}

export function bridgeRouter() {
  const router = express.Router();

  // ── WA → Voice: place a call now ──
  router.post("/calls", requireBearer, async (req, res) => {
    const err = validateRequest(req.body);
    if (err) return res.status(400).json({ accepted: false, error: err });

    const { request_id, org_id, phone, purpose, context = {}, callback_url } = req.body;
    if (purpose && !CALL_PURPOSES.includes(purpose)) {
      return res.status(400).json({
        accepted: false,
        error: `purpose must be one of ${CALL_PURPOSES.join(", ")}`,
      });
    }

    const existing = findByRequestId(request_id);
    if (existing?.response) return res.json(existing.response); // idempotent retry

    const entry = registerCall({
      requestId: request_id,
      orgId: org_id,
      phone,
      direction: "outbound",
      purpose: purpose || null,
      context,
      callbackUrl: callback_url || null,
      startLanguage: startLanguageFor(context),
    });

    try {
      const result = await launchCall(entry);
      entry.response = { accepted: true, call_id: result.sid, status: "queued" };
    } catch (e) {
      entry.response = { accepted: false, call_id: null, status: "rejected", error: e.message };
      return res.status(502).json(entry.response);
    }
    res.json(entry.response);
  });

  // ── WA → Voice: call back at a preferred time (or now) ──
  router.post("/callbacks", requireBearer, async (req, res) => {
    const err = validateRequest(req.body);
    if (err) return res.status(400).json({ accepted: false, error: err });

    const { request_id, org_id, phone, preferred_time, context = {} } = req.body;
    const existing = findByRequestId(request_id);
    if (existing?.response) return res.json(existing.response);

    const entry = registerCall({
      requestId: request_id,
      orgId: org_id,
      phone,
      direction: "outbound",
      purpose: "support_callback",
      context,
      startLanguage: startLanguageFor(context),
    });

    // If a future time was asked for, schedule in-process; otherwise call now.
    // (Single-node demo scheduling — durable scheduling is a deploy concern.)
    let delayMs = 0;
    let scheduledFor = null;
    if (preferred_time) {
      const t = Date.parse(preferred_time);
      if (!Number.isNaN(t) && t > Date.now()) {
        delayMs = Math.min(t - Date.now(), 24 * 60 * 60 * 1000); // cap at 24h
        scheduledFor = new Date(Date.now() + delayMs).toISOString();
      }
    }

    const callbackId = `cb-${crypto.randomUUID()}`;
    entry.response = { accepted: true, callback_id: callbackId, scheduled_for: scheduledFor };

    const fire = () =>
      launchCall(entry).catch((e) =>
        console.error(`[bridge] scheduled callback ${callbackId} failed: ${e.message}`)
      );
    if (delayMs > 0) setTimeout(fire, delayMs).unref?.();
    else fire();

    res.json(entry.response);
  });

  // ── Twilio → us: call lifecycle. On a final status, classify + report. ──
  router.post("/twilio/status", async (req, res) => {
    res.sendStatus(204); // ack immediately; the rest is async
    try {
      await handleTwilioStatus(req.body || {});
    } catch (e) {
      console.error(`[bridge] status handling failed: ${e.message}`);
    }
  });

  return router;
}

/**
 * Register an inbound call the moment Twilio fetches TwiML for it, so the
 * conversation gets reported to WhatsApp too (an inbound enquiry is a lead).
 */
export function registerInbound(twilioParams = {}) {
  const callSid = twilioParams.CallSid;
  const from = twilioParams.From;
  if (!callSid || findByCallSid(callSid)) return null;
  if (!E164.test(String(from || ""))) return null; // no usable caller id
  return registerCall({
    callSid,
    orgId: config.bridge.orgId,
    phone: from,
    direction: "inbound",
  });
}

/**
 * Inbound calls have no statusCallback (that's configured on the Twilio
 * number, not by us) — finalize them when the media stream ends instead.
 */
export async function finalizeInbound(callSid) {
  const entry = findByCallSid(callSid);
  if (!entry || entry.direction !== "inbound") return;
  if (!markCompleted(entry)) return;

  const { disposition, intent, summary } = await classifyCall(entry.transcript || []);
  await sendVoiceEvent(
    "call.completed",
    {
      call_id: callSid,
      phone: entry.phone,
      direction: "inbound",
      outcome: "completed",
      agent: "ai",
      duration_seconds: Math.round((Date.now() - entry.createdAt) / 1000),
      disposition,
      intent,
      transcript_summary: summary,
      language: entry.language,
    },
    { orgId: entry.orgId }
  );
}

const FINAL_STATUS_OUTCOME = {
  completed: "completed",
  busy: "busy",
  "no-answer": "no_answer",
  failed: "failed",
  canceled: "failed",
};

export async function handleTwilioStatus(params) {
  const { CallSid, CallStatus, CallDuration, AnsweredBy } = params;
  const outcomeBase = FINAL_STATUS_OUTCOME[CallStatus];
  if (!CallSid || !outcomeBase) return; // ringing/in-progress etc. — not final

  const entry = findByCallSid(CallSid);
  if (!entry) return; // not a bridge-tracked call (e.g. dashboard demo call)
  if (!markCompleted(entry)) return; // already reported

  // Twilio's status callback can beat the media stream's own stop event —
  // give attachTranscript a moment so the classifier sees the conversation.
  for (let i = 0; i < 10 && entry.transcript === null; i++) {
    await new Promise((r) => setTimeout(r, 500));
  }

  if (AnsweredBy) entry.answeredBy = AnsweredBy;
  const voicemail =
    outcomeBase === "completed" && /^machine/.test(entry.answeredBy || "");

  const { disposition, intent, summary } = await classifyCall(entry.transcript || []);

  await sendVoiceEvent(
    "call.completed",
    {
      call_id: CallSid,
      phone: entry.phone,
      direction: entry.direction,
      outcome: voicemail ? "voicemail" : outcomeBase,
      agent: "ai",
      duration_seconds: CallDuration ? parseInt(CallDuration, 10) : null,
      disposition,
      intent,
      transcript_summary: summary,
      language: entry.language,
    },
    { orgId: entry.orgId, url: entry.callbackUrl || undefined }
  );

  // The caller asked to be reached later — let WhatsApp start that follow-up.
  if (disposition === "callback_later") {
    await sendVoiceEvent(
      "callback_requested",
      {
        phone: entry.phone,
        reason: intent || "caller asked to be contacted later",
        preferred_time: null,
        context: summary,
        intent,
        agent: "ai",
      },
      { orgId: entry.orgId, url: entry.callbackUrl || undefined }
    );
  }
}
