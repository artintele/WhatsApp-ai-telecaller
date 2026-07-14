import { test, before, after, beforeEach } from "node:test";
import assert from "node:assert/strict";
import express from "express";

// Configure the bridge BEFORE the modules read their env.
process.env.VOICE_AGENT_API_KEY = "test-bridge-key";
process.env.VOICE_WEBHOOK_SECRET = "test-webhook-secret";

const { bridgeRouter, checkBearer, registerInbound, CALL_PURPOSES } = await import(
  "../server/bridge/api.js"
);
const { _clear, findByCallSid } = await import("../server/call/registry.js");

let server, base;

before(async () => {
  const app = express();
  app.use(express.json());
  app.use(bridgeRouter());
  await new Promise((resolve) => {
    server = app.listen(0, resolve);
  });
  base = `http://127.0.0.1:${server.address().port}`;
});

after(() => server?.close());
beforeEach(() => _clear());

const post = (path, body, token) =>
  fetch(`${base}${path}`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify(body),
  });

test("checkBearer is strict about format and value", () => {
  assert.equal(checkBearer("Bearer test-bridge-key"), true);
  assert.equal(checkBearer("Bearer wrong"), false);
  assert.equal(checkBearer("test-bridge-key"), false); // missing scheme
  assert.equal(checkBearer(undefined), false);
});

test("/calls rejects missing or wrong bearer", async () => {
  let res = await post("/calls", { request_id: "r", phone: "+911234567890" });
  assert.equal(res.status, 401);
  res = await post("/calls", { request_id: "r", phone: "+911234567890" }, "nope");
  assert.equal(res.status, 401);
});

test("/calls validates request shape", async () => {
  let res = await post("/calls", { phone: "+911234567890" }, "test-bridge-key");
  assert.equal(res.status, 400); // no request_id
  res = await post("/calls", { request_id: "r", phone: "12345" }, "test-bridge-key");
  assert.equal(res.status, 400); // not E.164
  res = await post(
    "/calls",
    { request_id: "r", phone: "+911234567890", purpose: "prank" },
    "test-bridge-key"
  );
  assert.equal(res.status, 400); // unknown purpose
});

test("/calls without Twilio rejects but replays the same answer on retry", async () => {
  const body = {
    request_id: "r-retry",
    org_id: "org-demo",
    phone: "+911234567890",
    purpose: CALL_PURPOSES[0],
  };
  const first = await post("/calls", body, "test-bridge-key");
  assert.equal(first.status, 502); // no Twilio creds in tests
  const firstJson = await first.json();
  assert.equal(firstJson.status, "rejected");

  const retry = await post("/calls", body, "test-bridge-key");
  assert.equal(retry.status, 200); // idempotent replay
  assert.deepEqual(await retry.json(), firstJson);
});

test("/callbacks accepts and schedules a future preferred_time", async () => {
  const preferred = new Date(Date.now() + 60 * 60 * 1000).toISOString();
  const res = await post(
    "/callbacks",
    { request_id: "cb-1", phone: "+911234567890", preferred_time: preferred },
    "test-bridge-key"
  );
  assert.equal(res.status, 200);
  const json = await res.json();
  assert.equal(json.accepted, true);
  assert.match(json.callback_id, /^cb-/);
  assert.ok(Date.parse(json.scheduled_for) > Date.now());
});

test("/twilio/status acks unknown calls without exploding", async () => {
  const res = await post("/twilio/status", { CallSid: "CA-none", CallStatus: "completed" });
  assert.equal(res.status, 204);
});

test("registerInbound tracks a caller with a usable number, once", () => {
  const entry = registerInbound({ CallSid: "CAin", From: "+919999999999" });
  assert.equal(entry.direction, "inbound");
  assert.equal(findByCallSid("CAin"), entry);
  assert.equal(registerInbound({ CallSid: "CAin", From: "+919999999999" }), null); // dup
  assert.equal(registerInbound({ CallSid: "CAin2", From: "anonymous" }), null); // no E.164
});
