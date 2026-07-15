import { test } from "node:test";
import assert from "node:assert/strict";

const { classifyCall, DISPOSITIONS } = await import("../server/bridge/disposition.js");

test("dispositions mirror the WhatsApp contract vocabulary", () => {
  assert.deepEqual(DISPOSITIONS, [
    "appointment_booked",
    "appointment_rescheduled",
    "appointment_cancelled",
    "demo_requested",
    "enquiry",
    "callback_later",
    "not_interested",
    "info_provided",
  ]);
});

test("classifyCall returns nulls when the caller never spoke (no network)", async () => {
  assert.deepEqual(await classifyCall([]), {
    disposition: null,
    intent: null,
    summary: null,
  });
  assert.deepEqual(await classifyCall([{ role: "model", text: "Hello!" }]), {
    disposition: null,
    intent: null,
    summary: null,
  });
});
