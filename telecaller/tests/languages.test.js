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
