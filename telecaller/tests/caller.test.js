import { test } from "node:test";
import assert from "node:assert/strict";

const { guessGender, extractName, askedForName, identityDirective } = await import(
  "../server/agent/caller.js"
);

// ── guessGender ──
test("common Indian names resolve confidently", () => {
  assert.equal(guessGender("Priya"), "female");
  assert.equal(guessGender("rahul"), "male");
  assert.equal(guessGender("Chiranth"), "male");
  assert.equal(guessGender("Anjali"), "female");
});

test("suffix rules catch names outside the lists", () => {
  assert.equal(guessGender("Ritika"), "female"); // -ika
  assert.equal(guessGender("Manish"), "male"); // -ish
  assert.equal(guessGender("Jayesh"), "male"); // -esh
});

test("unknown or ambiguous names return null — no sir/ma'am on a guess", () => {
  assert.equal(guessGender("Xyzabc"), null);
  assert.equal(guessGender(""), null);
  assert.equal(guessGender(null), null);
});

// ── extractName ──
test("extracts from natural introductions", () => {
  assert.equal(extractName("hi my name is Rahul"), "Rahul");
  assert.equal(extractName("this is priya sharma calling"), "Priya Sharma");
  assert.equal(extractName("myself Kunal"), "Kunal");
  assert.equal(extractName("mera naam Anjali hai"), "Anjali");
});

test("does not mistake ordinary sentences for names", () => {
  assert.equal(extractName("i am calling about my order"), null);
  assert.equal(extractName("i am interested in the plan"), null);
  assert.equal(extractName("what are your timings"), null);
});

test("bare short replies count only when the agent asked", () => {
  assert.equal(extractName("Chiranth", { agentAskedName: true }), "Chiranth");
  assert.equal(extractName("haan ji Rahul", { agentAskedName: true }), "Rahul");
  assert.equal(extractName("Chiranth", { agentAskedName: false }), null);
  assert.equal(extractName("no why do you ask", { agentAskedName: true }), null);
});

// ── askedForName ──
test("recognizes the agent asking for a name", () => {
  assert.ok(askedForName("By the way, may I know your name?"));
  assert.ok(askedForName("वैसे, आपका नाम जान सकती हूँ?"));
  assert.ok(!askedForName("The doctor's name is Dr. Mehta."));
  assert.ok(!askedForName("What time works for you?"));
});

// ── identityDirective ──
test("unknown caller: forbids sir/ma'am and asks once", () => {
  const d = identityDirective({ name: null, gender: null });
  assert.match(d, /NEVER address them as "sir"/);
  assert.match(d, /ask their name ONCE/);
});

test("known female caller unlocks ma'am; male unlocks sir", () => {
  const f = identityDirective({ name: "Priya", gender: "female" });
  assert.match(f, /Address her as "ma'am"/);
  assert.match(f, /Do NOT keep repeating "Priya ji"/);
  const m = identityDirective({ name: "Rahul", gender: "male" });
  assert.match(m, /Address him as "sir"/);
  assert.match(m, /Do NOT keep repeating "Rahul ji"/);
});

test("known name but uncertain gender stays neutral", () => {
  const d = identityDirective({ name: "Kiran", gender: null });
  assert.match(d, /do NOT use "sir"\/"ma'am"/);
  assert.match(d, /Kiran ji/);
});
