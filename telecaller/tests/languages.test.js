import { test } from "node:test";
import assert from "node:assert/strict";

process.env.DEFAULT_LANGUAGE = "en-IN";
const { resolveLanguage, defaultLanguage, languageInfo, SUPPORTED } = await import(
  "../server/languages.js"
);

test("supported languages are English and Hindi", () => {
  assert.deepEqual(SUPPORTED.sort(), ["en-IN", "hi-IN"]);
});

test("default language honors DEFAULT_LANGUAGE", () => {
  assert.equal(defaultLanguage(), "en-IN");
});

test("resolveLanguage follows a supported detection", () => {
  assert.equal(resolveLanguage("hi-IN", "en-IN"), "hi-IN");
  assert.equal(resolveLanguage("en-IN", "hi-IN"), "en-IN");
});

test("resolveLanguage normalizes bare codes", () => {
  assert.equal(resolveLanguage("hi", "en-IN"), "hi-IN");
  assert.equal(resolveLanguage("en", "hi-IN"), "en-IN");
});

test("resolveLanguage keeps current on unknown/unsupported/empty", () => {
  assert.equal(resolveLanguage("unknown", "hi-IN"), "hi-IN");
  assert.equal(resolveLanguage("kn-IN", "en-IN"), "en-IN"); // Kannada not wired yet
  assert.equal(resolveLanguage("", "hi-IN"), "hi-IN");
  assert.equal(resolveLanguage(null, "en-IN"), "en-IN");
});

test("every language carries a greeting and a speech directive", () => {
  for (const code of SUPPORTED) {
    const info = languageInfo(code);
    assert.ok(info.greeting.length > 10, `${code} greeting`);
    assert.match(info.directive, /HOW YOU TALK/, `${code} directive`);
  }
});

test("hindi greeting is native Devanagari, english greeting is Latin", () => {
  assert.match(languageInfo("hi-IN").greeting, /[ऀ-ॿ]/);
  assert.doesNotMatch(languageInfo("en-IN").greeting, /[ऀ-ॿ]/);
});

// ── refineLanguage: the smarter per-turn language decision ──
const { refineLanguage } = await import("../server/languages.js");

test("explicit language requests always win", () => {
  assert.equal(refineLanguage("can you speak in english please", "hi-IN", "hi-IN"), "en-IN");
  assert.equal(refineLanguage("हिंदी में बात करो", "en-IN", "en-IN"), "hi-IN");
  assert.equal(refineLanguage("hindi me baat karo", "en-IN", "en-IN"), "hi-IN");
});

test("pure-Latin transcript can't be Hindi — forces English", () => {
  assert.equal(refineLanguage("what are your timings tomorrow", "hi-IN", "hi-IN"), "en-IN");
});

test("Devanagari transcript with hi detection stays Hindi", () => {
  assert.equal(refineLanguage("मुझे appointment चाहिए", "hi-IN", "en-IN"), "hi-IN");
});

test("normal STT detection still followed when script agrees", () => {
  assert.equal(refineLanguage("okay sounds good", "en-IN", "hi-IN"), "en-IN");
  assert.equal(refineLanguage("", "unknown", "hi-IN"), "hi-IN");
});

test("casual explicit requests work too", () => {
  assert.equal(refineLanguage("english please", "hi-IN", "hi-IN"), "en-IN");
  assert.equal(refineLanguage("no, english please", "hi-IN", "hi-IN"), "en-IN");
  assert.equal(refineLanguage("can we talk in english", "hi-IN", "hi-IN"), "en-IN");
  assert.equal(refineLanguage("please hindi me boliye", "en-IN", "en-IN"), "hi-IN");
});

test("negated language mentions flip to the other language", () => {
  assert.equal(refineLanguage("hindi nahi aati", "hi-IN", "hi-IN"), "en-IN");
  assert.equal(refineLanguage("i don't understand hindi", "hi-IN", "hi-IN"), "en-IN");
  assert.equal(refineLanguage("no hindi please", "hi-IN", "hi-IN"), "en-IN");
  assert.equal(refineLanguage("english me mat bolo", "en-IN", "en-IN"), "hi-IN");
});

test("romanized Hindi does NOT get forced to English", () => {
  assert.equal(refineLanguage("haan theek hai bhaiya", "hi-IN", "hi-IN"), "hi-IN");
  assert.equal(refineLanguage("kal ka time milega kya", "hi-IN", "hi-IN"), "hi-IN");
});

test("mostly-English turn mislabelled hi-IN switches back to English", () => {
  assert.equal(
    refineLanguage("i want to book an appointment for tomorrow morning ठीक", "hi-IN", "hi-IN"),
    "en-IN"
  );
});

test("English transliterated into Devanagari switches back to English", () => {
  assert.equal(refineLanguage("व्हाट इज़ द प्राइस", "hi-IN", "hi-IN"), "en-IN");
  assert.equal(refineLanguage("ओके थैंक्स कैन यू टेल मी द टाइमिंग्स", "hi-IN", "hi-IN"), "en-IN");
});

test("mostly-Devanagari turn mislabelled en-IN switches to Hindi", () => {
  assert.equal(refineLanguage("मुझे कल का समय चाहिए", "en-IN", "en-IN"), "hi-IN");
});

test("genuine Hinglish (Hindi grammar + English loanwords) stays Hindi", () => {
  assert.equal(refineLanguage("मुझे अपॉइंटमेंट बुक करना है कल के लिए", "hi-IN", "hi-IN"), "hi-IN");
});
