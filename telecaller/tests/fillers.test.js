import { test } from "node:test";
import assert from "node:assert/strict";

const { FILLERS, FILLER_DELAYS, classifyTurn, pickFiller, fillerEligible } = await import(
  "../server/call/fillers.js"
);

// ── classifyTurn ──
test("look-it-up questions get 'check' stalls", () => {
  assert.equal(classifyTurn("what is the price of the full package"), "check");
  assert.equal(classifyTurn("appointment book karna hai kal ke liye"), "check");
  assert.equal(classifyTurn("आपकी timing क्या है"), "check");
  assert.equal(classifyTurn("do you have any slot available tomorrow"), "check");
});

test("open questions get 'think' sounds", () => {
  assert.equal(classifyTurn("why should i choose your service"), "think");
  assert.equal(classifyTurn("how does this whole thing work exactly"), "think");
  assert.equal(classifyTurn("क्या आप मुझे इसके बारे में बता सकते हैं"), "think");
});

test("plain statements get simple acks", () => {
  assert.equal(classifyTurn("i live near the main market in indiranagar"), "ack");
  assert.equal(classifyTurn("i was talking to someone from your office yesterday"), "ack");
});

// ── pickFiller ──
const noDrift = (values) => {
  let i = 0;
  return () => values[i++ % values.length];
};

test("picks a filler of the requested category", () => {
  const idx = pickFiller("check", [], noDrift([0.9, 0]));
  assert.equal(FILLERS[idx].cat, "check");
  const idx2 = pickFiller("ack", [], noDrift([0.9, 0]));
  assert.equal(FILLERS[idx2].cat, "ack");
});

test("never repeats a recently played clip", () => {
  const rand = noDrift([0.9, 0]);
  const first = pickFiller("ack", [], rand);
  const second = pickFiller("ack", [first], noDrift([0.9, 0]));
  assert.notEqual(second, first);
});

test("falls back gracefully when a category is exhausted", () => {
  const allAcks = FILLERS.map((f, i) => (f.cat === "ack" ? i : -1)).filter((i) => i >= 0);
  const idx = pickFiller("ack", allAcks, noDrift([0.9, 0]));
  assert.ok(!allAcks.includes(idx)); // had to leave the category
});

test("every category has clips and a delay", () => {
  for (const cat of ["ack", "think", "check"]) {
    assert.ok(FILLERS.some((f) => f.cat === cat), `clips for ${cat}`);
    assert.ok(FILLER_DELAYS[cat] > 0, `delay for ${cat}`);
  }
});

// ── fillerEligible ──
test("goodbyes and wrap-ups never get a stall", () => {
  assert.equal(fillerEligible("okay bye then talk to you later", 4), false);
  assert.equal(fillerEligible("thank you so much that's all", 4), false);
  assert.equal(fillerEligible("अच्छा ठीक है अब मैं फोन रखती हूँ", 4), false);
  assert.equal(fillerEligible("चलिए फिर बात करते हैं", 4), false);
});

test("real questions mid-call are eligible", () => {
  assert.equal(fillerEligible("can you check the price of the gold plan", 3), true);
});

test("opening exchange and trivial turns are not", () => {
  assert.equal(fillerEligible("can you check the price of the gold plan", 1), false);
  assert.equal(fillerEligible("haan ji", 3), false);
});
