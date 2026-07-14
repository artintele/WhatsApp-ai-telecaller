"""
Low-latency phone agent over Twilio Media Streams (bidirectional WebSocket).

Pipeline, all streaming, all overlapped:

    Twilio  --mulaw 8k-->  Saaras STT (VAD)  --text-->  Gemini  --text-->
    Bulbul TTS  --mulaw 8k-->  Twilio

vs. the old turn-based <Gather>/<Play> bridge in phone.py (5-10s/turn), this
keeps every stage streaming so the caller hears a reply in ~1-1.5s, and supports
barge-in: if the caller starts talking while the agent is speaking, we flush
Twilio's audio buffer and abort the in-flight reply.

Audio formats line up so there's zero resampling on the hot path:
  - Twilio sends/receives G.711 mu-law @ 8kHz (base64 in JSON frames).
  - Saaras accepts PCM16 @ 8kHz  -> we only mu-law->PCM decode inbound.
  - Bulbul emits mu-law @ 8kHz directly -> sent straight back to Twilio.

Enable by setting STREAMING_VOICE=1 (see phone.voice_answer) and GEMINI_API_KEY.
"""

import os
import json
import time
import base64
import asyncio
import random
import audioop  # stdlib in 3.11; mu-law <-> PCM16 codec

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

import store
import notify
import brain
from sarvam import SARVAM_API_KEY, TTS_MODEL, STT_MODEL, TTS_LANGS, LANG_NAMES, translate

# Bulbul v3 speakers (v2 names like "anushka" are rejected by v3).
_V3_SPEAKERS = {
    "aditya", "ritu", "ashutosh", "priya", "neha", "rahul", "pooja", "rohan",
    "simran", "kavya", "amit", "dev", "ishita", "shreya", "ratan", "varun",
    "manan", "sumit", "roopa", "kabir", "aayan", "shubh", "advait", "anand",
    "tanya", "tarun",
}

PHONE_LANG = os.environ.get("PHONE_LANG", "en-IN").strip()
_spk = os.environ.get("PHONE_SPEAKER", "ritu").strip().lower()
PHONE_SPEAKER = _spk if _spk in _V3_SPEAKERS else "ritu"
# Bulbul speaking rate (0.5-2.0, 1.0 = default). >1 = faster. Tunable via env.
try:
    PHONE_PACE = min(2.0, max(0.5, float(os.environ.get("PHONE_PACE", "1.0"))))
except ValueError:
    PHONE_PACE = 1.0


def _pace_for(lang: str) -> float:
    return PHONE_PACE
PHONE_SYSTEM = os.environ.get(
    "PHONE_SYSTEM",
    f"You are the friendly phone receptionist for {notify.INSTITUTION_NAME}, an "
    f"educational institution. Greet callers, answer questions about courses, "
    f"fees and admissions, and offer to book a callback or a campus visit.",
).strip()
VOICE_RULES = (
    " You're on a live phone call, so talk like a real person, not an assistant. "
    "Keep it to 1-2 short, natural spoken sentences with everyday contractions. "
    "React like a human and VARY how you respond — a genuine 'oh', 'ah, I see', or "
    "'right' when something actually warrants it — but never sound canned and never "
    "open every reply the same way. Sound warm, relaxed and conversational, never "
    "scripted or robotic. Keep things moving with a short follow-up question when it "
    "fits. If you don't know something, just say so naturally. Never use markdown, "
    "bullet points, emojis, headings, or stage directions like *laughs*."
)
GREETING = os.environ.get(
    "PHONE_GREETING",
    f"Hello! Thanks for calling {notify.INSTITUTION_NAME}. How can I help you today?",
)

# Client-provided style exemplars (few-shot) — how a real agent phrases things on
# these calls. Shown romanized for reference; the model must MATCH this exact
# style/tone/length/word-mix but write its reply in the native script (so the TTS
# pronounces it). Per the tuning notes, a handful of examples in-prompt beats RAG.
_KN_STYLE_EXAMPLES = (
    "\n\nHere is exactly how a good agent phrases things on these calls (written in"
    " romanized Kannada for your reference only). MATCH this style, tone, length"
    " and Kannada+English word mix precisely — short, calm, 'sir'/'madam' — but"
    " WRITE your actual reply in Kannada script, never in Latin letters.\n"
    "greeting: \"Namaskara sir, hospital inda maatadtaidini. Heli sir.\"\n"
    "hold a minute: \"Ondu nimisha sir, check maadtini.\"\n"
    "didn't understand: \"Kshamisi sir, innondu sari heli.\"\n"
    "closing: \"Sari sir, dhanyavaada. Olle dina iri.\"\n"
    "book appointment: \"Sari sir, appointment book maadtini. Yaava doctor bekittu?\"\n"
    "ask date: \"Yaava divasa beku sir?\"\n"
    "ask time: \"Morning beka evening beka sir?\"\n"
    "give slot: \"Naale morning 11 gantege slot ide sir.\"\n"
    "no slot: \"Ivattu full aagide sir. Naale nodona?\"\n"
    "confirm booking: \"Sari sir, book aagide. Number ge message baruttte.\"\n"
    "reschedule: \"Sari sir, bere divasa ge shift maadtini. Yaavaga beku?\"\n"
    "cancel: \"Sari sir, cancel maadtini. Confirm na?\"\n"
    "doctor unavailable: \"Anil sir ivattu illa sir. Naale iddaare.\"\n"
    "doctor on leave: \"Doctor leave alli iddaare sir. Monday wapas bartaare.\"\n"
    "department location: \"Nephrology mooraneya floor alli ide sir.\"\n"
    "opd timings: \"OPD morning 9 rinda 1 varege sir.\"\n"
    "visiting hours: \"Visiting time saayankaala 5 rinda 7 varege sir.\"\n"
    "reports ready: \"Report ready aagide sir. Reception alli collect maadi.\"\n"
    "billing: \"Billing ge counter number 2 ge hogi sir.\"\n"
    "insurance: \"Insurance card jothe tanni sir.\"\n"
    "emergency: \"Idu emergency aadre neravaagi casualty ge banni sir.\"\n"
    "ask patient name: \"Patient hesaru heli sir.\"\n"
    "ask phone number: \"Number kodi sir, note maadkotini.\""
)

# Flush a sentence to TTS as soon as it ends, or when the buffer gets long, so
# the agent starts talking before the LLM has finished the whole reply.
_SENTENCE_ENDS = ".!?।"          # includes Devanagari danda
_MAX_BUFFER_CHARS = 140

# How long the caller must keep talking (over the agent) before we treat it as a
# real interruption and stop. Short enough to feel responsive, long enough to
# ignore quick "ok"/"hmm" backchannels. Tunable via BARGE_DELAY env.
try:
    BARGE_DELAY = max(0.2, min(1.5, float(os.environ.get("BARGE_DELAY", "0.45"))))
except ValueError:
    BARGE_DELAY = 0.45

# Short backchannel fillers, pre-rendered per call and played the instant the
# caller stops talking — masks LLM+TTS latency so the reply feels instant. Kept
# minimal/non-lexical so they don't clash with the model's own wording.
_FILLERS = {
    # Mix of quick acks AND stall phrases — the stalls ("let me check", "one
    # moment") buy time while the model thinks/retrieves, so the caller never
    # hears dead air. Always English (natural code-switch on regional calls).
    "en-IN": ["Okay, let me check.", "Sure, one moment.", "Right, let me see.",
              "Okay.", "Let me check that for you.", "Got it, one sec.",
              "Sure.", "Let me just check."],
    "hi-IN": ["ठीक है।", "अच्छा।", "ठीक है जी।"],
    "kn-IN": ["ಆಯ್ತು.", "ಸರಿ.", "ಸರಿ ಸರಿ."],
    "ta-IN": ["சரி.", "சரிங்க.", "ஓகே."],
    "te-IN": ["సరే.", "అలాగే.", "ఓకే."],
    "ml-IN": ["ശരി.", "ഓക്കെ.", "ശരി ശരി."],
    "mr-IN": ["ठीक आहे.", "बरं.", "ओके."],
    "bn-IN": ["আচ্ছা।", "ঠিক আছে।", "ওকে।"],
    "gu-IN": ["બરાબર.", "સારું.", "ઓકે."],
}
# Caller utterances that should NOT get an acknowledgement prefix (greetings,
# yes/no, thanks) — saying "Sure, hello!" sounds robotic.
_NO_FILLER_WORDS = {
    "hello", "hi", "hey", "namaste", "namaskar", "namaskaram", "yes", "no",
    "okay", "ok", "yeah", "yup", "thanks", "thank", "bye", "goodbye", "hmm",
}

# Caller backchannels — short acknowledgements the agent should IGNORE while it's
# speaking (so "ok", "hmm", "haan" don't cut it off mid-sentence). Multilingual +
# romanized; combined with a short-length rule so it's language-agnostic.
_BACKCHANNELS = {
    "ok", "okay", "k", "hmm", "mhm", "mm", "uh", "uh huh", "yeah", "yep", "yes",
    "yup", "right", "sure", "fine", "cool", "nice", "got it", "alright", "true",
    "haan", "han", "ji", "achha", "acha", "theek", "theek hai", "sari", "seri",
    "aama", "aam", "avunu", "haudu", "aytu", "sare", "haan ji", "ohh", "oh",
    "okay got it", "ok got it", "okay okay", "ok ok", "yeah yeah", "alright then",
    "haan haan", "sari sari", "got it got it", "okay sure", "yeah okay", "oh okay",
}


def _is_backchannel(text: str) -> bool:
    """True if the caller utterance is just an acknowledgement (not a real turn)."""
    t = text.strip().lower().strip(".,!?…")
    if not t:
        return True
    if t in _BACKCHANNELS:
        return True
    # Very short utterances spoken over the agent are almost always backchannels.
    return len(t.split()) <= 2 and len(t) <= 14

router = APIRouter()


def _split_sentences(buf: str):
    """Return (complete_sentences, remainder) — split on sentence boundaries."""
    out, start = [], 0
    for i, ch in enumerate(buf):
        if ch in _SENTENCE_ENDS:
            seg = buf[start:i + 1].strip()
            if seg:
                out.append(seg)
            start = i + 1
    remainder = buf[start:]
    # If no boundary but the buffer is long, flush it to avoid stalling.
    if not out and len(remainder) >= _MAX_BUFFER_CHARS:
        out.append(remainder.strip())
        remainder = ""
    return out, remainder


class CallSession:
    """One live phone call: bridges a Twilio Media Stream to Sarvam + the LLM."""

    def __init__(self, ws: WebSocket, lead_id=None, lang=None, speaker=None):
        self.ws = ws
        self.stream_sid = None
        self.lead_id = int(lead_id) if lead_id and str(lead_id).isdigit() else None
        self.stt = None
        self.response_task = None
        self.speaking = False
        self._closed = False
        self._client = None
        self._stt_task = None
        # Reply/turn bookkeeping. History gets the full generated reply (or the
        # partial, if barged) — a simple, coherent memory. turn_id namespaces the
        # end-of-reply mark so a stale echo from a cancelled turn is ignored.
        self._turn_id = 0
        self._spoken = ""         # text generated so far this reply
        self._committed = False   # has this reply been written to history yet?
        self._play_t0 = 0.0       # when this reply's audio started playing (filler gate)
        self._line_busy_until = 0.0  # a filler clip occupies the line until this time
        self._last_barge = 0.0    # when the caller last cut the agent off
        self._filler_clips = []   # pre-rendered backchannel audio (mulaw bytes)
        self._filler_idx = 0
        self._user_turns = 0
        self._caller_speaking = False  # is the caller currently talking?
        # Initial language from the WS URL query (a fallback); the authoritative
        # value arrives in the Twilio "start" event's customParameters.
        self._set_language(lang, speaker)

    def _set_language(self, lang, speaker):
        """Resolve language/speaker and (re)build the system prompt. Called from
        __init__ (query-string fallback) and again on the 'start' event with the
        reliable customParameters value."""
        lang = (lang or PHONE_LANG).strip()
        self.auto = lang in ("", "auto")
        self.lang = lang if lang in TTS_LANGS else ("en-IN" if not self.auto else PHONE_LANG)
        self.stt_lang = "unknown" if self.auto else (lang if lang != "auto" else "en-IN")
        spk = (speaker or PHONE_SPEAKER).strip().lower()
        self.speaker = spk if spk in _V3_SPEAKERS else PHONE_SPEAKER
        self.translate_to = None  # set below when a specific non-English lang is chosen
        if self.auto:
            reply_rule = " Reply in the same language the caller speaks."
        else:
            # Direct native generation (Gemini is strong at Indian languages) — no
            # translate step, so it's faster, saves Sarvam credits, and lets us hit the
            # natural CASUAL register that translation can't. translate_to stays None.
            name = LANG_NAMES.get(self.lang, "English")
            reply_rule = (
                f" Speak {name} the way people actually talk on the phone — casual,"
                f" relaxed, warm, but CALM and matter-of-fact. This is the SINGLE"
                f" most important rule.\n"
                f"- Keep replies SHORT: 6–12 words per sentence, one idea per"
                f" sentence, and usually just 1 sentence (max 2). Short lines are"
                f" what keep the voice calm and flat instead of sing-song.\n"
                f"- Be calm and even. Do NOT sound dramatic, over-enthusiastic or"
                f" animated. No gushing, no exclamations.\n"
                f"- If something needs several steps, say ONE step, then pause and"
                f" ask if they want the next. Never a wall of text.\n"
                f"- Use SPOKEN, contracted verb forms, never textbook/written ones."
                f" (In Kannada: 'ಮಾಡ್ತೀನಿ', 'ಹೇಳ್ತೀನಿ', 'ಹೋಗ್ಬೇಕಾ', 'ಇದೆಯಾ' — NOT"
                f" 'ಮಾಡುತ್ತೇನೆ', 'ಇರುತ್ತದೆ'. Apply the same colloquial spoken register"
                f" for Hindi/Tamil/Telugu.)\n"
                f"- Keep everyday English and all technical/professional words in"
                f" English, mixed right in (check, Google, okay, confirm, booking,"
                f" number, appointment, report, doctor, department, time, book).\n"
                f"- Warm and friendly but respectful for a professional call (natural"
                f" 'ಸರ್'/'ಮೇಡಂ'), never stiff, never robotic.\n"
                f"- Write it all in the {name} script (English words can stay in Latin"
                f" or {name} script, whichever reads natural). No markdown, no lists.")
            # Kannada gets client-provided phrasing exemplars for spot-on wording.
            if self.lang == "kn-IN":
                reply_rule += _KN_STYLE_EXAMPLES
        # The persona/script is live-editable from the UI (saved in the DB) so the
        # client can set the context in front of the customer; falls back to default.
        try:
            base = (store.get_setting("phone_script") or "").strip() or PHONE_SYSTEM
        except Exception:
            base = PHONE_SYSTEM
        self.history = [{"role": "system", "content": base + VOICE_RULES + reply_rule}]

    # ---- Twilio I/O -------------------------------------------------------
    async def _safe_send(self, obj) -> bool:
        """Send a frame to Twilio, tolerating a socket that's closing/closed."""
        if self._closed or not self.stream_sid:
            return False
        try:
            await self.ws.send_text(json.dumps(obj))
            return True
        except Exception:
            self._closed = True  # socket gone — stop trying to send
            return False

    async def _send_audio(self, mulaw_bytes: bytes):
        await self._safe_send({
            "event": "media",
            "streamSid": self.stream_sid,
            "media": {"payload": base64.b64encode(mulaw_bytes).decode()},
        })

    async def _clear_twilio(self):
        """Drop audio already queued in Twilio's jitter buffer (barge-in)."""
        await self._safe_send({"event": "clear", "streamSid": self.stream_sid})

    async def _send_turn_mark(self):
        """Queue one mark after the whole reply's audio; Twilio echoes it when
        playback truly finishes on the phone. The turn id in the name lets us
        drop stale echoes from a barged-in (cancelled) turn."""
        await self._safe_send(
            {"event": "mark", "streamSid": self.stream_sid,
             "mark": {"name": f"t{self._turn_id}:end"}})

    def _commit(self):
        """Record the reply in LLM history exactly once. Called both on normal
        completion and on barge-in, so the model always remembers what it said
        (the full reply, or whatever was generated before it was cut off) — a
        simple, coherent memory rather than a fragile 'what was heard' estimate."""
        if self._committed:
            return
        self._committed = True
        text = self._spoken.strip()
        if text:
            self.history.append({"role": "assistant", "content": text})

    # ---- main loops -------------------------------------------------------
    async def run(self):
        from sarvamai import AsyncSarvamAI
        self._client = AsyncSarvamAI(api_subscription_key=SARVAM_API_KEY)
        try:
            # The Saaras connection is opened only after the "start" event, once
            # we know the language from customParameters (see _stt_session).
            await self._twilio_reader()
        except Exception as e:
            print(f"[stream] session error: {e}")
        finally:
            self._closed = True
            await self._cancel_response()
            if self._stt_task and not self._stt_task.done():
                self._stt_task.cancel()

    def _apply_start(self, msg):
        """Read the Twilio 'start' event: stream id + the per-call language/lead."""
        self.stream_sid = msg["start"]["streamSid"]
        params = msg["start"].get("customParameters") or {}
        # customParameters is Twilio's reliable channel (URL query strings on the
        # <Stream> are not consistently forwarded), so it wins over __init__.
        if params.get("lang") or params.get("speaker"):
            self._set_language(params.get("lang"), params.get("speaker"))
        lid = params.get("lead_id")
        if lid and str(lid).isdigit():
            self.lead_id = int(lid)
        print(f"[stream] start: lang={self.lang} stt={self.stt_lang} "
              f"speaker={self.speaker} lead={self.lead_id}")

    async def _stt_session(self):
        """Open Saaras in the chosen language, greet, then process transcripts."""
        try:
            async with self._client.speech_to_text_streaming.connect(
                language_code=self.stt_lang, model=STT_MODEL, sample_rate="8000",
                input_audio_codec="pcm_s16le", vad_signals="true",
                high_vad_sensitivity="true",
            ) as stt:
                self.stt = stt
                # Pre-render backchannel fillers in the background so they're ready
                # by the first caller turn (doesn't block the greeting).
                asyncio.create_task(self._prerender_fillers())
                self._start_response(greeting=True)  # greet in the chosen language
                await self._stt_reader()
        except asyncio.CancelledError:
            raise
        except Exception as e:
            print(f"[stream] stt session: {e}")

    async def _twilio_reader(self):
        """Read Twilio frames: capture stream id, decode caller audio to STT."""
        try:
            async for raw in self.ws.iter_text():
                msg = json.loads(raw)
                event = msg.get("event")
                if event == "start":
                    self._apply_start(msg)
                    self._stt_task = asyncio.create_task(self._stt_session())
                elif event == "media":
                    if self.stt is None:
                        continue  # Saaras still connecting (~150ms); skip early frames
                    payload = msg["media"]["payload"]
                    pcm16 = audioop.ulaw2lin(base64.b64decode(payload), 2)
                    await self.stt.transcribe(
                        audio=base64.b64encode(pcm16).decode(),
                        encoding="audio/wav", sample_rate=8000)
                elif event == "mark":
                    # Twilio finished playing this reply's audio on the phone ->
                    # the agent is truly done speaking (history was already
                    # recorded when the reply finished generating).
                    name = (msg.get("mark") or {}).get("name", "")
                    tid, _, tag = name.lstrip("t").partition(":")
                    if tag == "end" and tid.isdigit() and int(tid) == self._turn_id:
                        self.speaking = False
                elif event == "stop":
                    break
        except WebSocketDisconnect:
            pass
        except Exception as e:
            print(f"[stream] twilio reader: {e}")

    async def _stt_reader(self):
        """React to VAD events (barge-in) and final transcripts (new turn)."""
        try:
            while True:
                msg = await self.stt.recv()
                data = getattr(msg, "data", None)
                signal = getattr(data, "signal_type", None)
                transcript = getattr(data, "transcript", None)

                if signal == "START_SPEECH":
                    # Caller started talking. If the agent is speaking, let them
                    # interrupt — but only if they KEEP talking (debounced), so a
                    # quick "ok"/"hmm" doesn't cut the agent off.
                    self._caller_speaking = True
                    if self.speaking:
                        asyncio.create_task(self._maybe_bargein())
                    continue
                if signal == "END_SPEECH":
                    self._caller_speaking = False
                    continue
                if not (transcript and transcript.strip()):
                    continue

                text = transcript.strip()
                self._caller_speaking = False
                if _is_backchannel(text):
                    # Just an acknowledgement ("ok", "hmm", "ah ha"): while the
                    # agent is speaking, ignore it (don't cut it off); right after
                    # a barge-in, also ignore it — answering it caused the "I'm
                    # listening" loop. Either way, don't treat it as a real turn.
                    if self.speaking or time.monotonic() - self._last_barge < 2.0:
                        continue
                if self.speaking:
                    await self._barge_in()  # real turn that slipped past the debounce
                self._user_turns += 1
                self.history.append({"role": "user", "content": text})
                self._start_response()
        except Exception as e:
            print(f"[stream] stt reader: {e}")

    async def _maybe_bargein(self):
        """Stop the agent only if the caller keeps talking past the debounce window
        (a real interruption) — not for a quick 'ok'/'hmm'."""
        await asyncio.sleep(BARGE_DELAY)
        if self._caller_speaking and self.speaking:
            await self._barge_in()

    async def _prerender_fillers(self):
        """Render short acknowledgement clips. ALWAYS English ('Okay'/'Right') even
        when the call is in Tamil/Hindi — that's how bilingual Indians actually talk,
        and it avoids the regional TTS rendering the backchannel awkwardly."""
        try:
            from sarvamai import AsyncSarvamAI, AudioOutput
            phrases = _FILLERS["en-IN"]
            async with self._client.text_to_speech_streaming.connect(
                model=TTS_MODEL, send_completion_event="true") as tts:
                await tts.configure(
                    target_language_code="en-IN", speaker=self.speaker, pace=PHONE_PACE,
                    enable_preprocessing=True,
                    output_audio_codec="mulaw", speech_sample_rate=8000)
                for ph in phrases:
                    await tts.convert(ph)
                    await tts.flush()
                    clip = bytearray()
                    while True:
                        try:
                            m = await asyncio.wait_for(tts.recv(), timeout=4)
                        except asyncio.TimeoutError:
                            break
                        if isinstance(m, AudioOutput):
                            clip.extend(base64.b64decode(m.data.audio))
                        else:
                            break  # completion event for this phrase
                    if clip:
                        self._filler_clips.append(bytes(clip))
        except Exception as e:
            print(f"[stream] filler prerender: {e}")

    def _should_filler(self) -> bool:
        """Whether this turn is even a candidate for a stall clip — never on the
        opening turn, tiny replies, or goodbyes/thanks (saying 'let me check' to
        'bye' sounds absurd). Actually playing it is further latency-gated."""
        if self._user_turns <= 1:
            return False  # the opening exchange should never get a filler
        user = next((m["content"] for m in reversed(self.history)
                     if m["role"] == "user"), "")
        lower = user.lower()
        # Closing/social turns get a direct answer, never a stall.
        if any(w in lower for w in ("bye", "thank", "see you", "that's all",
                                    "nothing else", "no more", "great,")):
            return False
        words = lower.split()
        if len(words) < 3:
            return False  # trivial/short — answer directly
        if words[0].strip(".,!?:;") in _NO_FILLER_WORDS:
            return False
        return True  # real question -> cover the thinking time (if it's slow)

    async def _say(self, tts, text: str):
        """Translate the (English) text to the call's language if needed, then speak.
        Sarvam translate is sync, so run it off the event loop."""
        if self.translate_to and text.strip():
            text = await asyncio.to_thread(translate, text, self.translate_to)
        await tts.convert(text)

    async def _filler_if_slow(self, turn_id: int, delay: float = 0.8):
        """Play one stall clip ONLY if the reply hasn't started playing within
        `delay` seconds — fast turns get no canned 'let me check' at all. Scoped
        to its turn so a stale filler never leaks into the next reply."""
        try:
            await asyncio.sleep(delay)
            if (self._turn_id == turn_id and self.speaking
                    and not self._play_t0 and self._filler_clips):
                clip = random.choice(self._filler_clips)
                # Twilio queues the filler first; note when the line frees up so
                # the heard-time estimate for the real reply starts after it.
                self._line_busy_until = time.monotonic() + len(clip) / 8000.0
                await self._send_audio(clip)
        except asyncio.CancelledError:
            pass

    # ---- response generation ---------------------------------------------
    def _start_response(self, greeting: bool = False):
        """(Re)start the agent's reply, cancelling any in-flight one. The turn's
        identity and speaking state are set SYNCHRONOUSLY here (not later in
        _respond) so a late mark echo from the previous turn can't flip our state
        after the new turn has begun."""
        if self.response_task and not self.response_task.done():
            self.response_task.cancel()
        self._turn_id += 1
        self.speaking = True
        self._spoken = ""
        self._committed = False
        self._play_t0 = 0.0
        self.response_task = asyncio.create_task(self._respond(greeting=greeting))

    async def _cancel_response(self):
        # Cancelling the response task cascades to its own drain/filler tasks
        # (they're local to _respond and cancelled in its finally), so we only
        # need to stop the top-level task and wait for it to unwind.
        if self.response_task and not self.response_task.done():
            self.response_task.cancel()
            try:
                await self.response_task
            except (asyncio.CancelledError, Exception):
                pass

    async def _barge_in(self):
        """Caller started talking over the agent: flush what's queued and stop.
        Whatever the agent generated so far is recorded in history so its memory
        stays coherent."""
        self.speaking = False
        await self._clear_twilio()
        await self._cancel_response()
        self._commit()
        self._last_barge = time.monotonic()

    async def _respond(self, greeting: bool = False):
        """Speak a streamed LLM reply (or the opening greeting), in the chosen
        language. Identity/buffers are reset synchronously by _start_response."""
        my_turn = self._turn_id
        drain_task = filler_task = None
        try:
            from sarvamai import AsyncSarvamAI, AudioOutput
            client = AsyncSarvamAI(api_subscription_key=SARVAM_API_KEY)
            lang = self.lang if self.lang in TTS_LANGS else "en-IN"
            async with client.text_to_speech_streaming.connect(
                model=TTS_MODEL, send_completion_event="true") as tts:
                await tts.configure(
                    target_language_code=lang, speaker=self.speaker,
                    pace=_pace_for(lang), enable_preprocessing=True,
                    output_audio_codec="mulaw", speech_sample_rate=8000)

                drain_task = asyncio.create_task(self._drain_tts(tts, AudioOutput))

                # The greeting is generated from the persona/script so the caller
                # hears the RIGHT intro (e.g. "Namaste, BGS Hospital, this is
                # Asha…"). A stall clip plays only if the reply is slow to start.
                if greeting:
                    messages = self.history + [{
                        "role": "user",
                        "content": ("(The caller has just connected.) Greet them as "
                                    "your persona — introduce yourself and the place/"
                                    "company you represent — in one short, warm "
                                    "sentence, then ask how you can help."),
                    }]
                else:
                    messages = self.history
                    if self._should_filler():
                        filler_task = asyncio.create_task(self._filler_if_slow(my_turn))

                buf = ""
                async for piece in brain.llm_stream(messages):
                    self._spoken += piece
                    buf += piece
                    sentences, buf = _split_sentences(buf)
                    for s in sentences:
                        await self._say(tts, s)
                if buf.strip():
                    await self._say(tts, buf.strip())

                # Record the full reply in history the moment generation finishes
                # (a barge-in commits the partial instead). Then wait for Twilio
                # to confirm playback before we consider the agent done speaking.
                self._commit()
                await tts.flush()
                await drain_task
                await self._send_turn_mark()  # speaking stays True until Twilio echoes it
        except asyncio.CancelledError:
            raise
        except Exception as e:
            print(f"[stream] respond: {e}")
            self.speaking = False
        finally:
            for t in (filler_task, drain_task):
                if t and not t.done():
                    t.cancel()

    async def _drain_tts(self, tts, AudioOutput):
        """Forward TTS audio chunks to Twilio until the completion event. Notes
        when playback starts so the latency-gated filler knows the reply is live."""
        try:
            while True:
                msg = await tts.recv()
                if isinstance(msg, AudioOutput):
                    if not self._play_t0:
                        # Twilio plays on receipt — but after any queued filler clip.
                        self._play_t0 = max(time.monotonic(), self._line_busy_until)
                    await self._send_audio(base64.b64decode(msg.data.audio))
                else:
                    # EventResponse (final) or ErrorResponse -> reply finished.
                    break
        except asyncio.CancelledError:
            raise
        except Exception as e:
            print(f"[stream] drain: {e}")


@router.websocket("/twilio/media")
async def media_stream(ws: WebSocket):
    await ws.accept()
    q = ws.query_params
    session = CallSession(ws, lead_id=q.get("lead_id"),
                          lang=q.get("lang"), speaker=q.get("speaker"))
    try:
        await session.run()
    except WebSocketDisconnect:
        pass
    finally:
        # Fire the post-call follow-up sequence, same as the turn-based path.
        if session.lead_id:
            try:
                store.log_message(session.lead_id, "voice", "Call completed", "sent")
                notify.start_sequence(session.lead_id, "new_lead")
            except Exception as e:
                print(f"[stream] followup: {e}")
