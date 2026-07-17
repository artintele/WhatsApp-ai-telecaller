import { test } from "node:test";
import assert from "node:assert/strict";

const { stripBookToken, parseBookToken, availabilityBlock, conflictNote } = await import(
  "../server/call/booking.js"
);
const { bookSlot } = await import("../server/services/appointments.js");

test("stripBookToken: the [BOOK:] token never reaches TTS", () => {
  assert.equal(
    stripBookToken("Perfect, Friday 3 baje pakka! [BOOK: 2026-07-18 15:00 | Rahul]").trim(),
    "Perfect, Friday 3 baje pakka!"
  );
  // token alone -> nothing left to speak
  assert.equal(stripBookToken("[BOOK: 2026-07-18 15:00 | Rahul]").trim(), "");
  // a fragment cut mid-token by the sentence splitter is stripped too
  assert.equal(stripBookToken("Done! [BOOK: 2026-07-18").trim(), "Done!");
  // multiple tokens (shouldn't happen, but the guard holds)
  assert.equal(stripBookToken("[BOOK: a] hi [BOOK: b]").trim(), "hi");
  // ordinary bracketed text survives
  assert.equal(stripBookToken("Call us [today] please"), "Call us [today] please");
  assert.ok(!/\[BOOK:/.test(stripBookToken("ok [BOOK: 2026-07-18 15:00 | X] bye")));
});

test("parseBookToken extracts the slot and the caller name", () => {
  assert.deepEqual(parseBookToken("Great! [BOOK: 2026-07-18 15:00 | Rahul Sharma]"), {
    slot: "2026-07-18 15:00",
    name: "Rahul Sharma",
  });
  assert.deepEqual(parseBookToken("[BOOK: 2026-07-18 15:00]"), {
    slot: "2026-07-18 15:00",
    name: null,
  });
  assert.equal(parseBookToken("no token here"), null);
  assert.equal(parseBookToken(""), null);
});

test("availabilityBlock lists at most 10 slots and forbids inventing others", () => {
  const slots = Array.from(
    { length: 12 },
    (_, i) => `2026-07-20 ${String(9 + i).padStart(2, "0")}:00`
  );
  const block = availabilityBlock(slots);
  assert.match(block, /LIVE APPOINTMENT AVAILABILITY/);
  assert.match(block, /never invent/);
  assert.ok(block.includes(slots[9])); // 10th slot in
  assert.ok(!block.includes(slots[10])); // 11th slot out
  assert.equal(availabilityBlock([]), ""); // no slots -> no block at all
});

test("409 path: bookSlot conflict feeds the corrective SYSTEM NOTE", async () => {
  const open = ["2026-07-18 11:00", "2026-07-18 12:00", "2026-07-18 13:00", "2026-07-18 14:00"];
  const result = await bookSlot(
    { slot: "2026-07-18 10:00", phone: "+911234567890" },
    {
      fetchImpl: async () => ({
        ok: false,
        status: 409,
        json: async () => ({ ok: false, reason: "slot_taken", open }),
      }),
    }
  );
  assert.equal(result.ok, false);
  const note = conflictNote(result.open);
  assert.match(note, /^SYSTEM NOTE \(not the caller\)/);
  assert.match(note, /JUST taken/);
  // exactly the top 3 fresh slots are offered
  assert.ok(note.includes("2026-07-18 11:00"));
  assert.ok(note.includes("2026-07-18 13:00"));
  assert.ok(!note.includes("2026-07-18 14:00"));
});

test("conflictNote degrades gracefully when nothing is open", () => {
  assert.match(conflictNote([]), /follow up on WhatsApp/);
});
