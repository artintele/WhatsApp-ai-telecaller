import { test } from "node:test";
import assert from "node:assert/strict";
import crypto from "node:crypto";

const { signBody, buildEnvelope } = await import("../server/bridge/events.js");

test("signBody produces the contract's sha256=<hex> header over the raw body", () => {
  const raw = '{"hello":"world"}';
  const secret = "test-webhook-secret";
  const expected =
    "sha256=" + crypto.createHmac("sha256", secret).update(raw, "utf8").digest("hex");
  assert.equal(signBody(raw, secret), expected);
});

test("different body or secret changes the signature", () => {
  const sig = signBody("abc", "s1");
  assert.notEqual(signBody("abd", "s1"), sig);
  assert.notEqual(signBody("abc", "s2"), sig);
});

test("buildEnvelope emits a valid v1.0 contract envelope", () => {
  const env = buildEnvelope("call.completed", "org-42", { phone: "+911234567890" });
  assert.match(env.event_id, /^[0-9a-f-]{36}$/);
  assert.equal(env.event_type, "call.completed");
  assert.equal(env.org_id, "org-42");
  assert.equal(env.version, "1.0");
  assert.ok(!Number.isNaN(Date.parse(env.occurred_at)));
  assert.deepEqual(env.data, { phone: "+911234567890" });
});

test("buildEnvelope falls back to the configured org id", () => {
  const env = buildEnvelope("callback_requested", null, {});
  assert.ok(env.org_id.length > 0);
});
