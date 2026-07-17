import { test } from "node:test";
import assert from "node:assert/strict";

// No network in tests — every call injects a fake fetchImpl.
const { fetchOpenSlots, bookSlot } = await import("../server/services/appointments.js");

const jsonResponse = (status, body) => ({
  ok: status >= 200 && status < 300,
  status,
  json: async () => body,
});

test("fetchOpenSlots returns the open list on success", async () => {
  const slots = ["2026-07-18 10:00", "2026-07-18 11:00"];
  const open = await fetchOpenSlots({
    fetchImpl: async () => jsonResponse(200, { open: slots }),
  });
  assert.deepEqual(open, slots);
});

test("fetchOpenSlots returns [] on network error, non-2xx and bad payloads", async () => {
  assert.deepEqual(
    await fetchOpenSlots({ fetchImpl: async () => { throw new Error("ECONNREFUSED"); } }),
    []
  );
  assert.deepEqual(await fetchOpenSlots({ fetchImpl: async () => jsonResponse(500, {}) }), []);
  assert.deepEqual(
    await fetchOpenSlots({
      fetchImpl: async () => ({ ok: true, json: async () => { throw new Error("bad json"); } }),
    }),
    []
  );
  assert.deepEqual(
    await fetchOpenSlots({ fetchImpl: async () => jsonResponse(200, { open: "nope" }) }),
    []
  );
});

test("bookSlot sends the contract request and returns ok on 200", async () => {
  let captured = null;
  const res = await bookSlot(
    { slot: "2026-07-18 10:00", phone: "+911234567890", name: "Rahul" },
    {
      fetchImpl: async (url, init) => {
        captured = { url, init };
        return jsonResponse(200, { ok: true });
      },
    }
  );
  assert.deepEqual(res, { ok: true });
  assert.match(captured.url, /\/api\/appointments\/book$/);
  assert.equal(captured.init.method, "POST");
  assert.equal(captured.init.headers["X-Demo-Key"], process.env.DEMO_API_KEY || "demo-key");
  assert.deepEqual(JSON.parse(captured.init.body), {
    slot: "2026-07-18 10:00",
    phone: "+911234567890",
    name: "Rahul",
    via: "call",
  });
});

test("bookSlot surfaces the fresh open list on a 409 conflict", async () => {
  const open = ["2026-07-18 11:00", "2026-07-18 12:00"];
  const res = await bookSlot(
    { slot: "2026-07-18 10:00", phone: "+911234567890" },
    { fetchImpl: async () => jsonResponse(409, { ok: false, reason: "slot_taken", open }) }
  );
  assert.deepEqual(res, { ok: false, open });
});

test("bookSlot returns {ok:false, open:[]} when the API is unreachable", async () => {
  const res = await bookSlot(
    { slot: "2026-07-18 10:00", phone: "+911234567890" },
    { fetchImpl: async () => { throw new Error("timeout"); } }
  );
  assert.deepEqual(res, { ok: false, open: [] });
});
