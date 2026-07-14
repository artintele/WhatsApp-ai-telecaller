"""
Twilio Voice telephony — the AI agent over a real phone line.

Turn-based bridge (keeps the Sarvam Bulbul voice, the differentiator):
  answer  -> <Play> a Bulbul greeting, then <Gather input="speech">
  turn    -> Sarvam chat() on the caller's speech, <Play> the Bulbul reply,
             <Gather> again, until the caller hangs up
  status  -> a no-answer/busy/failed call marks the lead 'missed' and fires the
             missed-call follow-up sequence; a completed call fires new_lead.

Generated reply audio is held in memory and served at /audio/{token}.wav so
Twilio's <Play> can fetch it. This requires PUBLIC_BASE_URL to be reachable by
Twilio (a deployed HTTPS URL or a tunnel) — localhost will not work.
"""

import os
import base64
import secrets
import time

from fastapi import APIRouter, Request, Response

import store
import notify
from sarvam import chat, tts, DEFAULT_SYSTEM, VOICE_RULES

PUBLIC_BASE_URL = os.environ.get("PUBLIC_BASE_URL", "").strip().rstrip("/")
# When set, answered calls use the low-latency Media Streams pipeline
# (phone_stream.py) instead of the turn-based <Gather>/<Play> bridge below.
STREAMING_VOICE = os.environ.get("STREAMING_VOICE", "").strip() in ("1", "true", "yes")
PHONE_LANG = os.environ.get("PHONE_LANG", "en-IN").strip()
PHONE_SPEAKER = os.environ.get("PHONE_SPEAKER", "priya").strip()
PHONE_SYSTEM = os.environ.get(
    "PHONE_SYSTEM",
    f"You are the friendly phone receptionist for {notify.INSTITUTION_NAME}, an "
    f"educational institution. Greet callers, answer questions about courses, fees "
    f"and admissions, and offer to book a callback or a campus visit.",
).strip()
GREETING = os.environ.get(
    "PHONE_GREETING",
    f"Hello! Thanks for calling {notify.INSTITUTION_NAME}. How can I help you today?",
)

router = APIRouter()

# In-memory state. Conversations are short-lived; this is intentionally simple.
_audio = {}          # token -> (wav_bytes, created_at)
_calls = {}          # call_sid -> {"lead_id": int|None, "history": list}
_AUDIO_TTL = 600     # seconds


def _host(request: Request) -> str:
    """Absolute base URL for building <Play> links Twilio can reach."""
    return PUBLIC_BASE_URL or str(request.base_url).rstrip("/")


def _store_audio(b64_wav: str) -> str:
    token = secrets.token_urlsafe(12)
    _audio[token] = (base64.b64decode(b64_wav), time.time())
    # Opportunistic cleanup of expired clips.
    cutoff = time.time() - _AUDIO_TTL
    for k in [k for k, (_, ts) in _audio.items() if ts < cutoff]:
        _audio.pop(k, None)
    return token


def _say_twiml(request: Request, text: str, gather: bool, call_sid: str) -> str:
    """Build TwiML that plays a Sarvam-voiced clip and optionally gathers speech."""
    from twilio.twiml.voice_response import VoiceResponse, Gather  # lazy import

    vr = VoiceResponse()
    try:
        token = _store_audio(tts(text, PHONE_LANG, PHONE_SPEAKER))
        play_url = f"{_host(request)}/audio/{token}.wav"
    except Exception as e:
        print(f"[phone] TTS failed ({e}); falling back to Twilio <Say>")
        play_url = None

    if gather:
        g = Gather(input="speech", method="POST", speech_timeout="auto",
                   language=PHONE_LANG,
                   action=f"/twilio/voice/turn?call_sid={call_sid}")
        if play_url:
            g.play(play_url)
        else:
            g.say(text)
        vr.append(g)
        # If the caller said nothing, end gracefully.
        vr.say("I didn't hear anything. Goodbye for now.")
        vr.hangup()
    else:
        if play_url:
            vr.play(play_url)
        else:
            vr.say(text)
    return str(vr)


def _xml(twiml: str) -> Response:
    return Response(content=twiml, media_type="application/xml")


def _stream_twiml(request: Request, lead_id, lang=None, speaker=None) -> str:
    """TwiML that hands the call to the bidirectional Media Stream (phone_stream).

    lead_id / lang / speaker travel in the WS URL query string so phone_stream
    knows them before the first audio frame (the Saaras connection's language
    must be set at connect time).
    """
    from twilio.twiml.voice_response import VoiceResponse, Connect, Stream  # lazy
    from urllib.parse import urlencode

    base = PUBLIC_BASE_URL or str(request.base_url).rstrip("/")
    ws_url = base.replace("https://", "wss://").replace("http://", "ws://") + "/twilio/media"
    qs = {k: v for k, v in {"lead_id": lead_id, "lang": lang, "speaker": speaker}.items() if v}
    if qs:
        ws_url += "?" + urlencode(qs)
    vr = VoiceResponse()
    connect = Connect()
    stream = Stream(url=ws_url)
    # customParameters are the reliable way to pass data to a Media Stream —
    # Twilio does not consistently forward the <Stream> URL's query string.
    if lead_id:
        stream.parameter(name="lead_id", value=str(lead_id))
    if lang:
        stream.parameter(name="lang", value=str(lang))
    if speaker:
        stream.parameter(name="speaker", value=str(speaker))
    connect.append(stream)
    vr.append(connect)
    return str(vr)


# --------------------------------------------------------------------------- #
# Outbound call trigger (called from the /api/leads/{id}/call route)
# --------------------------------------------------------------------------- #
def place_outbound_call(lead, lang=None, speaker=None):
    client = notify._twilio_client()
    if not (client and notify.TWILIO_NUMBER):
        return "not_configured", None, "TWILIO_NUMBER / credentials not set"
    if not PUBLIC_BASE_URL:
        return "not_configured", None, "PUBLIC_BASE_URL not set (Twilio cannot reach webhooks)"
    try:
        from urllib.parse import urlencode
        answer_qs = urlencode({k: v for k, v in
                               {"lead_id": lead["id"], "lang": lang, "speaker": speaker}.items() if v})
        call = client.calls.create(
            to=lead["phone"],
            from_=notify.TWILIO_NUMBER,
            url=f"{PUBLIC_BASE_URL}/twilio/voice/answer?{answer_qs}",
            status_callback=f"{PUBLIC_BASE_URL}/twilio/voice/status?lead_id={lead['id']}",
            status_callback_event=["completed", "no-answer", "busy", "failed"],
        )
        store.set_lead_status(lead["id"], "called")
        store.log_message(lead["id"], "voice", "Outbound call placed", "sent",
                          provider_sid=call.sid)
        return "sent", call.sid, None
    except Exception as e:
        return "failed", None, str(e)


# --------------------------------------------------------------------------- #
# Twilio webhooks
# --------------------------------------------------------------------------- #
@router.post("/twilio/voice/answer")
async def voice_answer(request: Request):
    form = await request.form()
    call_sid = form.get("CallSid", "")
    lead_id = request.query_params.get("lead_id")

    if STREAMING_VOICE:
        # Low-latency path: ensure a lead exists (inbound callers have none yet)
        # so the post-call follow-up has something to attach to, then bridge the
        # call into the Media Stream.
        lid = int(lead_id) if lead_id and lead_id.isdigit() else None
        if not lid:
            from_number = form.get("From", "")
            if from_number:
                lid = store.create_lead(name=from_number, phone=from_number,
                                        source="inbound_call")
        lang = request.query_params.get("lang")
        speaker = request.query_params.get("speaker")
        return _xml(_stream_twiml(request, lid, lang=lang, speaker=speaker))

    _calls[call_sid] = {
        "lead_id": int(lead_id) if lead_id else None,
        "history": [{"role": "system", "content": PHONE_SYSTEM + VOICE_RULES}],
    }
    return _xml(_say_twiml(request, GREETING, gather=True, call_sid=call_sid))


@router.post("/twilio/voice/turn")
async def voice_turn(request: Request):
    form = await request.form()
    call_sid = request.query_params.get("call_sid") or form.get("CallSid", "")
    speech = (form.get("SpeechResult") or "").strip()
    state = _calls.get(call_sid) or {"lead_id": None,
                                     "history": [{"role": "system", "content": PHONE_SYSTEM + VOICE_RULES}]}

    if not speech:
        return _xml(_say_twiml(request, "Sorry, I didn't catch that. Could you say it again?",
                               gather=True, call_sid=call_sid))

    state["history"].append({"role": "user", "content": speech})
    try:
        reply = chat(state["history"]) or "Could you please repeat that?"
    except Exception as e:
        print(f"[phone] chat failed ({e})")
        reply = "Sorry, I'm having trouble right now. We'll call you back shortly."
    state["history"].append({"role": "assistant", "content": reply})
    _calls[call_sid] = state
    return _xml(_say_twiml(request, reply, gather=True, call_sid=call_sid))


@router.post("/twilio/voice/status")
async def voice_status(request: Request):
    form = await request.form()
    call_sid = form.get("CallSid", "")
    call_status = (form.get("CallStatus") or "").lower()
    lead_id = request.query_params.get("lead_id")
    from_number = form.get("From", "")

    # Resolve which lead this call concerns.
    state = _calls.get(call_sid) or {}
    lid = int(lead_id) if lead_id else state.get("lead_id")
    if not lid and from_number:  # inbound from an unknown number -> create a lead
        lid = store.create_lead(name=from_number, phone=from_number, source="inbound_call")

    if lid:
        if call_status in ("no-answer", "busy", "failed", "canceled"):
            store.set_lead_status(lid, "missed")
            store.log_message(lid, "voice", f"Call {call_status}", "failed")
            notify.start_sequence(lid, "missed_call")
        elif call_status == "completed" and not STREAMING_VOICE:
            # In streaming mode the Media Stream WS close fires this instead,
            # so we don't double-send the follow-up.
            store.log_message(lid, "voice", "Call completed", "sent")
            notify.start_sequence(lid, "new_lead")

    _calls.pop(call_sid, None)
    return Response(status_code=204)


@router.get("/audio/{token}.wav")
def serve_audio(token: str):
    item = _audio.get(token)
    if not item:
        return Response(status_code=404)
    return Response(content=item[0], media_type="audio/wav")
