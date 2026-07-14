// ─────────────────────────────────────────────────────────────
// Voice → WhatsApp events, per VOICE_BRIDGE_CONTRACT.md v1.0.
//
// Every event is a versioned envelope, HMAC-SHA256 signed over the
// exact raw body with VOICE_WEBHOOK_SECRET:
//   X-Voice-Signature-256: sha256=<hex>
// The WhatsApp side verifies the signature, dedupes on event_id,
// and replies 200 {"status":"duplicate"} on redelivery — so a
// retry here is always safe.
// ─────────────────────────────────────────────────────────────
import crypto from "node:crypto";
import { config } from "../config.js";

export function signBody(rawBody, secret) {
  return (
    "sha256=" +
    crypto.createHmac("sha256", secret).update(rawBody, "utf8").digest("hex")
  );
}

/** Build the contract envelope for an event. */
export function buildEnvelope(eventType, orgId, data) {
  return {
    event_id: crypto.randomUUID(),
    event_type: eventType,
    occurred_at: new Date().toISOString(),
    org_id: orgId || config.bridge.orgId,
    version: "1.0",
    data,
  };
}

const RETRY_DELAYS_MS = [0, 2000, 10000]; // immediate, then 2s, then 10s

/**
 * Sign and POST an event to the WhatsApp agent.
 * @param {string} eventType  "call.completed" | "callback_requested"
 * @param {object} data       type-specific payload per the contract
 * @param {object} [opts]     { orgId, url } — url falls back to VOICE_WEBHOOK_URL
 * @returns {Promise<boolean>} true if the event was accepted (2xx)
 */
export async function sendVoiceEvent(eventType, data, opts = {}) {
  const url = opts.url || config.bridge.webhookUrl;
  const secret = config.bridge.webhookSecret;
  if (!url || !secret) {
    console.warn(
      `[bridge] ${eventType} NOT sent — VOICE_WEBHOOK_URL / VOICE_WEBHOOK_SECRET not configured`
    );
    return false;
  }

  const envelope = buildEnvelope(eventType, opts.orgId, data);
  const raw = JSON.stringify(envelope);
  const signature = signBody(raw, secret);

  for (let attempt = 0; attempt < RETRY_DELAYS_MS.length; attempt++) {
    if (RETRY_DELAYS_MS[attempt] > 0) {
      await new Promise((r) => setTimeout(r, RETRY_DELAYS_MS[attempt]));
    }
    try {
      const res = await fetch(url, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-Voice-Signature-256": signature,
        },
        body: raw,
      });
      if (res.ok) {
        console.log(`[bridge] ${eventType} delivered (${envelope.event_id})`);
        return true;
      }
      // 4xx = our payload/trust problem; retrying identical bytes won't help.
      if (res.status >= 400 && res.status < 500) {
        console.error(
          `[bridge] ${eventType} rejected ${res.status}: ${await res.text()}`
        );
        return false;
      }
      console.warn(`[bridge] ${eventType} got ${res.status}, retrying…`);
    } catch (err) {
      console.warn(`[bridge] ${eventType} send failed (${err.message}), retrying…`);
    }
  }
  console.error(`[bridge] ${eventType} NOT delivered after retries`);
  return false;
}
