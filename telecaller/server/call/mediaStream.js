// ─────────────────────────────────────────────────────────────
// Real-time turn manager for a Twilio Media Stream.
//
// Built for human-like response time + clean interruption:
//   • Don't clip the caller's first syllable   -> pre-roll ring buffer.
//   • Don't guess a fixed mic level             -> adaptive noise floor.
//   • Start talking on the FIRST sentence        -> stream Gemini, and
//     synthesize + speak each sentence while the rest is still generating
//     (a pipeline, not a wait-for-everything). This is the big latency win.
//   • Instant barge-in                           -> a continuous playback
//     queue we can flush + an AbortController that cancels the in-flight
//     LLM/TTS the moment the caller talks over the agent.
//
// Flow per call:
//   1. Twilio connects the WS and sends "start"; agent greets first.
//   2. Caller speaks; VAD on 20ms frames, keeping ~300ms before onset.
//   3. End-of-turn: μ-law -> WAV -> Sarvam STT -> stream Gemini ->
//      per-sentence Sarvam TTS -> paced μ-law frames -> Twilio.
//   4. Barge-in: sustained speech over the agent aborts generation, flushes
//      Twilio's buffer, and captures the caller from their first word.
// ─────────────────────────────────────────────────────────────
import {
  mulawBufferToPcm16,
  pcm16ToMulawBuffer,
  pcm16ToWav,
  resamplePcm16,
  rms,
} from "../audio/mulaw.js";
import { speechToText, textToSpeechPcm, ensureLanguage } from "../services/sarvam.js";
import { generateReplyStream } from "../services/gemini.js";
import { getAgent } from "../agent/persona.js";
import { extractName, guessGender, askedForName, identityDirective } from "../agent/caller.js";
import { defaultLanguage, refineLanguage, languageInfo } from "../languages.js";
import { FILLERS, FILLER_DELAYS, FILLER_PROBABILITY, classifyTurn, pickFiller, fillerEligible } from "./fillers.js";
import { emitTranscript, emitStatus } from "./bus.js";
import { fetchOpenSlots, bookSlot } from "../services/appointments.js";
import { stripBookToken, parseBookToken, availabilityBlock, conflictNote } from "./booking.js";

// Frame geometry: Twilio streams 20ms μ-law frames @ 8kHz = 160 samples/bytes.
const FRAME_MS = 20;
const FRAME_BYTES = 160;

// ── Voice-activity detection (endpointing) ──────────────────────
const PREROLL_FRAMES = 15; // ~300ms captured *before* onset so no clipped syllable
const END_SILENCE_MS = 500; // trailing silence that ends the caller's turn (snappy)
const MIN_SPEECH_MS = 250; // discard blips shorter than this (coughs, clicks)
const ONSET_FRAMES = 2; // consecutive loud frames needed to confirm speech started
const SPEECH_FACTOR = 3.0; // speech energy must exceed floor * this…
const MIN_SPEECH_RMS = 0.012; // …and this absolute floor (so pure silence never counts)
const NOISE_EMA = 0.05; // how fast the noise floor tracks the line

// ── Barge-in (caller talks over the agent) ──────────────────────
const BARGEIN_FRAMES = 22; // ~440ms sustained speech interrupts the agent — long
// enough that a quick backchannel ("ok", "हाँ", "hmm") never cuts her off,
// short enough that a real interruption still feels instant.
const BARGEIN_FACTOR = 4.5; // must be clearly louder than the noise floor…
const BARGEIN_MIN_RMS = 0.03; // …and this absolute floor, to ignore line echo
const BARGEIN_GRACE_MS = 350; // ignore "barge-in" in the first 350ms of agent audio

// Sentence boundary for streaming TTS (Devanagari danda + Latin enders).
const SENTENCE_ENDER = /[।.?!]/;

// ── Human-ness: canned backchannel/stall clips ───────────────────
// Pre-rendered once per process and played ONLY when the real reply is slow
// to start — masks LLM+TTS latency so the caller never hears dead air.
// Always English regardless of call language: that's how bilingual Indians
// actually talk ("Okay, one minute…" mid-Hindi is natural code-switching).
// WHICH clip plays is decided per turn by call/fillers.js: the caller's last
// turn is classified (statement / open question / look-it-up) and a filler of
// the matching kind is picked, with recency memory — like a human, an "okay
// okay" for information and a "let me just check once" for a price question.

let fillerClips = null; // Buffer[] of 8kHz μ-law audio, parallel to FILLERS
let fillerRendering = false;
async function ensureFillerClips() {
  if (fillerClips || fillerRendering) return;
  fillerRendering = true;
  try {
    const clips = [];
    const BATCH = 5; // parallel TTS, but gentle on Sarvam rate limits
    for (let i = 0; i < FILLERS.length; i += BATCH) {
      const rendered = await Promise.all(
        FILLERS.slice(i, i + BATCH).map(async ({ text: ph }) => {
          const { pcm, sampleRate } = await textToSpeechPcm(ph, {
            sampleRate: 8000,
            languageCode: "en-IN",
          });
          const pcm8k = sampleRate === 8000 ? pcm : resamplePcm16(pcm, sampleRate, 8000);
          return pcm16ToMulawBuffer(pcm8k);
        })
      );
      clips.push(...rendered);
    }
    fillerClips = clips;
    console.log(`[fillers] ${clips.length} backchannel clips pre-rendered`);
  } catch (e) {
    fillerRendering = false; // allow a retry on the next call
    console.warn(`[fillers] prerender failed: ${e.message}`);
  }
}

export function handleMediaStream(ws, options = {}) {
  let streamSid = null;
  let callSid = null;
  const history = []; // {role:'user'|'model', text}
  const agent = getAgent();
  // Bilingual state: greet in the starting language, then follow the caller —
  // every turn's detected language becomes the reply language.
  let language = options.startLanguage || defaultLanguage();
  let userTurns = 0; // real caller turns — gates the stall fillers
  // Who's on the line. No sir/ma'am until we have a name; gender is guessed
  // from the name (agent/caller.js) and only a confident guess unlocks it.
  const caller = { name: null, gender: null };
  const recentFillers = []; // last few clip indices — don't repeat
  // When the call was placed by the WhatsApp agent, the bridge registry carries
  // its purpose + context — surfaced to the LLM so the agent knows why it called.
  let contextPrompt = "";
  // Live appointment booking: open slots are fetched at call start (never
  // blocking the greeting) and surfaced to the LLM via availabilityPrompt;
  // a hidden [BOOK: …] token in a reply triggers a REAL booking against the
  // WhatsApp agent's appointments API (services/appointments.js).
  let availabilityPrompt = "";
  let openSlots = [];
  let callerPhone = "unknown"; // outbound: registry entry; inbound: TwiML <Parameter>
  const log = (...a) => console.log(`[call ${streamSid || "?"}]`, ...a);

  // ── VAD / capture state ──
  let processing = false; // running STT; ignore inbound audio
  let agentSpeaking = false; // generating or playing audio out to the caller
  let agentSpeakStart = 0; // when the first audio frame went out (for barge-in grace)
  let firstFrameSent = false; // has any audio of the current utterance been sent?
  let inSpeech = false; // caller is currently talking
  let silenceMs = 0;
  let speechMs = 0;
  let bargeInCount = 0;
  let noiseFloor = 0.01; // adaptive line-noise estimate (RMS)
  const preroll = []; // ring buffer of the last PREROLL_FRAMES inbound frames
  let userFrames = []; // captured PCM frames for the current turn

  // ── Playback / generation state ──
  let playQueue = []; // μ-law frames waiting to go to Twilio
  let playTimer = null; // drains playQueue at real-time (one frame / 20ms)
  let genDone = false; // generation finished; drain the queue then mark done
  let currentAbort = null; // aborts the in-flight LLM+TTS on barge-in

  function resetCapture() {
    inSpeech = false;
    silenceMs = 0;
    speechMs = 0;
    bargeInCount = 0;
    userFrames = [];
  }

  function speechThreshold() {
    return Math.max(MIN_SPEECH_RMS, noiseFloor * SPEECH_FACTOR);
  }

  function sendMark(name) {
    if (streamSid) ws.send(JSON.stringify({ event: "mark", streamSid, mark: { name } }));
  }

  function clearPlayback() {
    if (streamSid) ws.send(JSON.stringify({ event: "clear", streamSid }));
  }

  /** Continuous playback loop: one 20ms frame per tick; mark when drained. */
  function startPlayback() {
    if (playTimer) return;
    playTimer = setInterval(() => {
      if (playQueue.length > 0) {
        const frame = playQueue.shift();
        if (!firstFrameSent) {
          firstFrameSent = true;
          agentSpeakStart = Date.now(); // grace window starts at real audio
        }
        ws.send(
          JSON.stringify({
            event: "media",
            streamSid,
            media: { payload: frame.toString("base64") },
          })
        );
        return;
      }
      // Queue empty. If generation is done, we've said everything -> mark.
      // Otherwise we're just waiting for the next sentence to synthesize.
      if (genDone) {
        clearInterval(playTimer);
        playTimer = null;
        // Twilio echoes this once the caller has actually heard it all, which
        // is our cue to resume listening (avoids hearing our own tail).
        sendMark("agent-done");
      }
    }, FRAME_MS);
  }

  /** Reset per-utterance playback state. Does NOT flush Twilio. */
  function beginSpeaking() {
    if (playTimer) {
      clearInterval(playTimer);
      playTimer = null;
    }
    agentSpeaking = true;
    firstFrameSent = false;
    genDone = false;
    agentSpeakStart = Date.now();
    playQueue = [];
  }

  /** Stop everything the agent is saying and flush Twilio's buffer (barge-in). */
  function interrupt() {
    if (currentAbort) {
      try {
        currentAbort.abort();
      } catch {}
      currentAbort = null;
    }
    if (playTimer) {
      clearInterval(playTimer);
      playTimer = null;
    }
    if (firstFrameSent) clearPlayback(); // flush what Twilio has buffered
    playQueue = [];
    genDone = false;
    agentSpeaking = false;
    firstFrameSent = false;
  }

  /** Synthesize one segment and append its frames to the live playback queue. */
  async function synthAndEnqueue(text, signal) {
    const t = text.trim();
    if (!t) return;
    const { pcm, sampleRate } = await textToSpeechPcm(t, {
      sampleRate: 8000,
      languageCode: language,
      signal,
    });
    if (signal.aborted) return;
    const pcm8k = sampleRate === 8000 ? pcm : resamplePcm16(pcm, sampleRate, 8000);
    const mulaw = pcm16ToMulawBuffer(pcm8k);
    for (let i = 0; i < mulaw.length; i += FRAME_BYTES) {
      playQueue.push(mulaw.subarray(i, Math.min(i + FRAME_BYTES, mulaw.length)));
    }
    startPlayback();
  }

  /** Speak a fixed line (the greeting). */
  async function speakOnce(text) {
    if (!text || !streamSid) return;
    beginSpeaking();
    const ctrl = new AbortController();
    currentAbort = ctrl;
    try {
      await synthAndEnqueue(text, ctrl.signal);
    } catch (err) {
      if (err.name !== "AbortError") emitStatus("error", `TTS failed: ${err.message}`, streamSid);
    }
    if (!ctrl.signal.aborted) {
      genDone = true;
      startPlayback();
    }
  }

  /**
   * Stream a reply: Gemini token stream -> speak each sentence as it completes,
   * so the caller hears the first words while the rest is still being written.
   */
  async function respond() {
    beginSpeaking();
    const ctrl = new AbortController();
    currentAbort = ctrl;
    const t0 = Date.now();

    // Human-ness: if the real reply hasn't started quickly enough, bridge the
    // silence with a pre-rendered clip — one that FITS the turn: an ack for a
    // statement, a thinking sound for an open question, a "let me check" for
    // something we'd look up. Acks fire sooner (a reaction); checks take a
    // beat longer (she "turned to look").
    const lastUser = history.length ? history[history.length - 1].text : "";
    if (
      fillerClips?.length &&
      fillerEligible(lastUser, userTurns) &&
      Math.random() < FILLER_PROBABILITY // don't narrate every pause
    ) {
      const cat = classifyTurn(lastUser);
      setTimeout(() => {
        if (ctrl.signal.aborted || firstFrameSent || !agentSpeaking) return;
        const idx = pickFiller(cat, recentFillers);
        recentFillers.push(idx);
        if (recentFillers.length > 4) recentFillers.shift();
        const clip = fillerClips[idx];
        if (!clip) return;
        log(`filler [${cat}]: "${FILLERS[idx].text}"`);
        for (let i = 0; i < clip.length; i += FRAME_BYTES) {
          playQueue.push(clip.subarray(i, Math.min(i + FRAME_BYTES, clip.length)));
        }
        startPlayback();
      }, FILLER_DELAYS[cat] ?? 800);
    }
    let full = "";
    let buffer = "";
    let spokeAny = false;
    let firstAudioMs = 0;

    try {
      for await (const delta of generateReplyStream({
        systemPrompt: agent.systemPrompt + contextPrompt + availabilityPrompt + identityDirective(caller),
        history,
        language,
        signal: ctrl.signal,
      })) {
        if (ctrl.signal.aborted) break;
        full += delta;
        buffer += delta;

        // Flush every complete sentence to TTS immediately.
        const segments = [];
        let idx;
        while ((idx = buffer.search(SENTENCE_ENDER)) >= 0) {
          segments.push(buffer.slice(0, idx + 1));
          buffer = buffer.slice(idx + 1).replace(/^\s+/, "");
        }
        // Kick off the very first audio early even without a full sentence.
        if (!spokeAny && segments.length === 0 && buffer.length > 55) {
          const sp = buffer.lastIndexOf(" ");
          if (sp > 15) {
            segments.push(buffer.slice(0, sp));
            buffer = buffer.slice(sp + 1);
          }
        }
        for (const seg of segments) {
          if (ctrl.signal.aborted) break;
          // Guard: the hidden [BOOK:] token (or a cut fragment) never reaches TTS.
          const clean = stripBookToken(seg);
          if (!clean.trim()) continue;
          await synthAndEnqueue(clean, ctrl.signal);
          if (!spokeAny) {
            spokeAny = true;
            firstAudioMs = Date.now() - t0;
          }
        }
      }
      if (!ctrl.signal.aborted && stripBookToken(buffer).trim()) {
        await synthAndEnqueue(stripBookToken(buffer), ctrl.signal);
      }
    } catch (err) {
      if (err.name !== "AbortError") {
        log("stream ERROR:", err.message);
        emitStatus("error", err.message, streamSid);
      }
    }

    if (ctrl.signal.aborted) return; // barged in — interrupt() already tidied up
    genDone = true;
    startPlayback();

    // The [BOOK:] token stays out of history/transcript — only its effect lands.
    const booking = parseBookToken(full);
    const reply = stripBookToken(full).trim();
    if (reply) {
      history.push({ role: "model", text: reply });
      emitTranscript("agent", reply, streamSid);
      log(`reply "${reply}" | first audio in ${firstAudioMs || "-"}ms`);
    }
    if (booking) await handleBooking(booking, ctrl.signal);
  }

  /**
   * The LLM confirmed a slot (hidden [BOOK:] token). Book it for real.
   * Success: the spoken reply already confirmed it — just log + drop the slot
   * from the availability block. Conflict (someone booked it seconds ago):
   * push a corrective SYSTEM NOTE and have her fix it out loud immediately.
   */
  async function handleBooking({ slot, name }, signal) {
    const result = await bookSlot({
      slot,
      phone: callerPhone,
      name: name || caller.name || undefined,
    });
    if (result.ok) {
      openSlots = openSlots.filter((s) => s !== slot); // that slot is gone now
      availabilityPrompt = availabilityBlock(openSlots);
      log(`booked ${slot} for ${callerPhone}`);
      emitStatus("booking", `Booked ${slot}`, streamSid);
      return;
    }
    // 409 (or booking failure): the confirmation she just spoke is wrong.
    openSlots = result.open?.length ? result.open : openSlots.filter((s) => s !== slot);
    availabilityPrompt = availabilityBlock(openSlots);
    log(`booking conflict on ${slot} — correcting out loud`);
    emitStatus("booking", `Slot ${slot} taken — offering alternatives`, streamSid);
    history.push({ role: "user", text: conflictNote(openSlots) });
    // Skip the spoken correction only if the caller already barged in — their
    // next turn will see the SYSTEM NOTE in history anyway.
    if (!signal.aborted) await respond();
  }

  /** End-of-turn: transcribe -> stream reply. */
  async function finalizeTurn() {
    if (processing || userFrames.length === 0) {
      resetCapture();
      return;
    }
    processing = true;
    inSpeech = false;

    // Concatenate captured PCM frames.
    const total = userFrames.reduce((n, f) => n + f.length, 0);
    const pcm = new Int16Array(total);
    let off = 0;
    for (const f of userFrames) {
      pcm.set(f, off);
      off += f.length;
    }
    const captureSec = (total / 8000).toFixed(1);
    resetCapture();

    try {
      const t0 = Date.now();
      const wav = pcm16ToWav(pcm, 8000);
      const { transcript, languageCode } = await speechToText(wav); // auto-detect
      const next = refineLanguage(transcript, languageCode, language);
      if (next !== language) {
        log(`language switch: ${language} -> ${next}`);
        emitStatus("language", `Caller speaking ${languageInfo(next).label}`, streamSid);
        language = next;
      }
      log(`turn: captured ${captureSec}s -> STT [${language}] "${transcript}" (${Date.now() - t0}ms)`);

      if (!transcript) {
        processing = false;
        return;
      }
      emitTranscript("user", transcript, streamSid);
      history.push({ role: "user", text: transcript });
      userTurns++;

      // Identity: fish the caller's name out of what they just said. A bare
      // short reply also counts when our previous line asked for the name.
      if (!caller.name) {
        const lastAgent = [...history].reverse().find((m) => m.role === "model")?.text;
        const name = extractName(transcript, { agentAskedName: askedForName(lastAgent) });
        if (name) {
          caller.name = name;
          caller.gender = guessGender(name);
          log(`caller identified: ${name} (${caller.gender || "gender unknown — staying neutral"})`);
          emitStatus("caller", `Caller: ${name}${caller.gender ? ` (${caller.gender})` : ""}`, streamSid);
        }
      }

      processing = false;
      await respond();
    } catch (err) {
      processing = false;
      log("ERROR in turn:", err.message);
      emitStatus("error", err.message, streamSid);
    }
  }

  ws.on("message", async (raw) => {
    let msg;
    try {
      msg = JSON.parse(raw.toString());
    } catch {
      return;
    }

    switch (msg.event) {
      case "start": {
        streamSid = msg.start.streamSid;
        callSid = msg.start.callSid || null;
        void ensureFillerClips(); // warm the stall clips while we greet
        // Live availability — fetched in parallel with the greeting so it never
        // delays the first word; the prompt block appears once the fetch lands.
        void fetchOpenSlots().then((slots) => {
          openSlots = slots;
          availabilityPrompt = availabilityBlock(openSlots);
          if (slots.length) log(`availability: ${slots.length} open slots`);
        });
        const entry = callSid ? options.lookup?.(callSid) : null;
        if (entry?.startLanguage) language = entry.startLanguage;
        // Who to book for: outbound calls know the number from the registry;
        // inbound calls get it via the TwiML <Parameter> (Twilio's "From").
        callerPhone = entry?.phone || msg.start.customParameters?.callerPhone || "unknown";
        // If the WhatsApp bridge already knows who we're calling, start with
        // their name (and a gender guess) instead of asking on the phone.
        const knownName =
          entry?.context?.fields?.name ||
          entry?.context?.fields?.customer_name ||
          entry?.context?.fields?.full_name;
        if (knownName) {
          caller.name = String(knownName).trim();
          caller.gender = guessGender(caller.name);
          log(`caller known from bridge: ${caller.name} (${caller.gender || "gender unknown"})`);
        }
        if (entry?.purpose || entry?.context?.summary) {
          contextPrompt = `\n\n## THIS CALL'S CONTEXT (from the WhatsApp conversation)\n`;
          if (entry.purpose) contextPrompt += `- Purpose of this call: ${entry.purpose.replace(/_/g, " ")}\n`;
          if (entry.context?.summary) contextPrompt += `- Background: ${entry.context.summary}\n`;
          if (entry.context?.fields && Object.keys(entry.context.fields).length) {
            contextPrompt += `- Known details: ${JSON.stringify(entry.context.fields)}\n`;
          }
          contextPrompt += `You called them (outbound) — open naturally for that purpose.`;
        }
        emitStatus("connected", `Stream ${streamSid} started (${languageInfo(language).label} greeting)`, streamSid);
        const tg = Date.now();
        const greeting = agent.greeting
          ? await ensureLanguage(agent.greeting, language)
          : languageInfo(language).greeting;
        history.push({ role: "model", text: greeting });
        emitTranscript("agent", greeting, streamSid);
        log(`greeting ready in ${Date.now() - tg}ms [${language}]: "${greeting}"`);
        await speakOnce(greeting);
        break;
      }

      case "media": {
        const payload = msg.media?.payload;
        if (!payload) return;
        const pcm = mulawBufferToPcm16(Buffer.from(payload, "base64"));
        const energy = rms(pcm);

        // Keep the rolling pre-roll window fresh at all times.
        const pushPreroll = () => {
          preroll.push(pcm);
          if (preroll.length > PREROLL_FRAMES) preroll.shift();
        };

        if (agentSpeaking) {
          // Only consider barge-in once audio is actually playing.
          if (firstFrameSent) {
            const bargeThreshold = Math.max(BARGEIN_MIN_RMS, noiseFloor * BARGEIN_FACTOR);
            if (Date.now() - agentSpeakStart > BARGEIN_GRACE_MS && energy > bargeThreshold) {
              bargeInCount++;
              if (bargeInCount >= BARGEIN_FRAMES) {
                log("barge-in — caller interrupted");
                emitStatus("bargein", "Caller interrupted the agent", streamSid);
                interrupt();
                // Capture the caller from their very first word (pre-roll).
                inSpeech = true;
                userFrames = preroll.slice();
                userFrames.push(pcm);
                speechMs = bargeInCount * FRAME_MS;
                silenceMs = 0;
                bargeInCount = 0;
              }
            } else if (energy <= bargeThreshold) {
              bargeInCount = 0;
            }
          }
          pushPreroll();
          return;
        }

        if (processing) {
          pushPreroll();
          return;
        }

        const threshold = speechThreshold();
        if (energy > threshold) {
          if (!inSpeech) {
            speechMs += FRAME_MS;
            if (speechMs >= ONSET_FRAMES * FRAME_MS) {
              inSpeech = true;
              userFrames = preroll.slice(); // prepend the un-clipped onset
              userFrames.push(pcm);
              silenceMs = 0;
            }
          } else {
            userFrames.push(pcm);
            speechMs += FRAME_MS;
            silenceMs = 0;
          }
        } else {
          // Below threshold. Let the floor track the quiet line.
          noiseFloor = (1 - NOISE_EMA) * noiseFloor + NOISE_EMA * energy;
          if (inSpeech) {
            userFrames.push(pcm); // keep trailing silence for a natural cutoff
            silenceMs += FRAME_MS;
            if (silenceMs >= END_SILENCE_MS) {
              if (speechMs >= MIN_SPEECH_MS) {
                await finalizeTurn();
              } else {
                resetCapture(); // too short — discard and keep listening
              }
            }
          } else {
            speechMs = 0;
          }
        }
        pushPreroll();
        break;
      }

      case "mark": {
        // Only honor the completion mark if we're still in the speaking state
        // (a barge-in may have already moved us to listening).
        if (msg.mark?.name === "agent-done" && agentSpeaking) {
          agentSpeaking = false;
          firstFrameSent = false;
          resetCapture();
        }
        break;
      }

      case "stop": {
        log("stream STOP (caller hung up / Twilio closed stream)");
        interrupt();
        emitStatus("ended", "Caller hung up / stream stopped", streamSid);
        options.onCallEnded?.({ callSid, streamSid, history: [...history], language });
        break;
      }
    }
  });

  ws.on("close", () => {
    interrupt();
    log("WebSocket closed");
    emitStatus("closed", "WebSocket closed", streamSid);
    // A close without a "stop" frame still ends the call — report it once
    // (attachTranscript is idempotent; finalize is guarded by markCompleted).
    options.onCallEnded?.({ callSid, streamSid, history: [...history], language });
  });
  ws.on("error", (e) => {
    interrupt();
    log("WS error:", e.message);
    emitStatus("error", `WS error: ${e.message}`, streamSid);
  });
}
