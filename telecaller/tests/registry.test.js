import { test, beforeEach } from "node:test";
import assert from "node:assert/strict";

const {
  registerCall,
  bindCallSid,
  findByRequestId,
  findByCallSid,
  attachTranscript,
  markCompleted,
  _clear,
} = await import("../server/call/registry.js");

beforeEach(() => _clear());

test("register + find by request id and call sid", () => {
  const entry = registerCall({
    requestId: "req-1",
    orgId: "org-demo",
    phone: "+911234567890",
    purpose: "sales_demo",
  });
  assert.equal(findByRequestId("req-1"), entry);
  assert.equal(findByCallSid("CAxxx"), null);

  bindCallSid(entry, "CAxxx");
  assert.equal(findByCallSid("CAxxx"), entry);
});

test("attachTranscript stores what was said and the final language", () => {
  const entry = registerCall({ callSid: "CA1", orgId: "o", phone: "+911111111111" });
  const history = [
    { role: "model", text: "Hello! This is Priya." },
    { role: "user", text: "मुझे appointment book करनी है" },
  ];
  const got = attachTranscript("CA1", history, "hi-IN");
  assert.equal(got, entry);
  assert.deepEqual(entry.transcript, history);
  assert.equal(entry.language, "hi-IN");
  assert.equal(attachTranscript("CA-unknown", history, "hi-IN"), null);
});

test("markCompleted fires exactly once per call", () => {
  const entry = registerCall({ callSid: "CA2", orgId: "o", phone: "+911111111111" });
  assert.equal(markCompleted(entry), true);
  assert.equal(markCompleted(entry), false); // duplicate status callback
});
