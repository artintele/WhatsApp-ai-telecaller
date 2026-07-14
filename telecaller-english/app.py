"""
Sarvam Live Voice Demo
======================
A tiny, single-file FastAPI app that holds a real, dynamic voice conversation
with Sarvam AI's models. Speak (or type) -> it transcribes, thinks, and replies
out loud in an Indian-language voice. Nothing is scripted.

Pipeline (all real Sarvam REST endpoints):
    mic audio  ->  Saaras v3  (speech-to-text, auto language detect)
               ->  Sarvam-M / Sarvam-30B  (chat completion)
               ->  Bulbul v3  (text-to-speech, female voice)
               ->  browser plays the reply

The API key never leaves the server. The browser only ever talks to this app.

Run:
    pip install -r requirements.txt
    export SARVAM_API_KEY="sk_your_key_here"
    python app.py
    # open http://localhost:8000
"""

import os
import json
import time
import asyncio

import uvicorn
from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel

# Sarvam plumbing lives in sarvam.py so the web demo, the messaging engine and
# the phone agent all share the same helpers without circular imports.
from sarvam import (
    stt, chat, tts,
    SARVAM_API_KEY, CHAT_MODEL,
    DEFAULT_SYSTEM, VOICE_RULES, LANG_NAMES,
)
import store
import notify
import phone
import phone_stream

app = FastAPI(title="Sarvam Live Voice Demo")
app.include_router(phone.router)
app.include_router(phone_stream.router)  # low-latency Media Streams WebSocket


@app.on_event("startup")
async def _startup():
    store.init_db()
    asyncio.create_task(_followup_poller())


async def _followup_poller():
    """Periodically send any follow-up steps that have come due."""
    while True:
        try:
            await asyncio.to_thread(notify.process_due_steps)
        except Exception as e:
            print(f"[poller] error: {e}")
        await asyncio.sleep(notify.POLL_INTERVAL)


# --------------------------------------------------------------------------- #
# Routes
# --------------------------------------------------------------------------- #
@app.get("/health")
def health():
    return {"key_loaded": bool(SARVAM_API_KEY), "chat_model": CHAT_MODEL}


@app.post("/api/turn")
async def turn(
    audio: UploadFile = File(None),
    text: str = Form(None),
    history: str = Form("[]"),
    system: str = Form(""),
    language: str = Form("auto"),
    speaker: str = Form("priya"),
):
    if not SARVAM_API_KEY:
        raise HTTPException(400, "SARVAM_API_KEY is not set on the server.")

    timings = {"stt": 0, "llm": 0, "tts": 0}

    # 1) Caller speech -> text
    if audio is not None:
        raw = await audio.read()
        hint = "unknown" if language == "auto" else language
        t = time.time()
        user_text, detected = stt(raw, audio.filename, audio.content_type, hint)
        timings["stt"] = int((time.time() - t) * 1000)
    else:
        user_text = (text or "").strip()
        detected = None if language == "auto" else language

    if not user_text:
        raise HTTPException(400, "No speech detected. Try again, a little closer to the mic.")

    # 2) Think
    try:
        prior = json.loads(history)
        if not isinstance(prior, list):
            prior = []
    except Exception:
        prior = []

    # Reply-language directive: a specific selection forces that language;
    # "auto" lets the model mirror whatever language the caller used.
    if language == "auto":
        lang_rule = " Always reply in the same language the caller used."
    else:
        lang_rule = f" Always reply in {LANG_NAMES.get(language, 'English')}, regardless of the language the caller used."

    sys_prompt = (system.strip() or DEFAULT_SYSTEM) + VOICE_RULES + lang_rule
    messages = [{"role": "system", "content": sys_prompt}] + prior
    messages.append({"role": "user", "content": user_text})

    t = time.time()
    reply = chat(messages)
    timings["llm"] = int((time.time() - t) * 1000)
    if not reply:
        reply = "Sorry, I didn't catch that. Could you say it again?"

    # 3) Speak. Match the reply voice to the caller's language when auto-detecting.
    out_lang = language if language != "auto" else (detected or "en-IN")
    t = time.time()
    audio_b64 = tts(reply, out_lang, speaker)
    timings["tts"] = int((time.time() - t) * 1000)

    return JSONResponse({
        "user_text": user_text,
        "assistant_text": reply,
        "audio": audio_b64,
        "language": out_lang,
        "timings": timings,
    })


# --------------------------------------------------------------------------- #
# Leads & follow-up API
# --------------------------------------------------------------------------- #
class LeadIn(BaseModel):
    name: str
    phone: str
    email: str | None = None
    notes: str | None = None


@app.post("/api/leads")
def create_lead(lead: LeadIn):
    if not lead.name.strip() or not lead.phone.strip():
        raise HTTPException(400, "name and phone are required")
    lead_id = store.create_lead(lead.name.strip(), lead.phone.strip(),
                                (lead.email or "").strip() or None,
                                (lead.notes or "").strip() or None)
    return {"id": lead_id, **store.get_lead(lead_id)}


@app.get("/api/leads")
def get_leads():
    return store.list_leads()


@app.get("/api/leads/{lead_id}")
def get_lead_detail(lead_id: int):
    lead = store.get_lead(lead_id)
    if not lead:
        raise HTTPException(404, "lead not found")
    return {**lead, "messages": store.list_messages(lead_id)}


@app.post("/api/leads/{lead_id}/followup")
def start_followup(lead_id: int, type: str = "new_lead"):
    if not store.get_lead(lead_id):
        raise HTTPException(404, "lead not found")
    seq_type = "missed_call" if type == "missed" else "new_lead"
    channels = notify.start_sequence(lead_id, seq_type)
    return {"ok": True, "sequence": seq_type, "channels": channels}


class AgentConfig(BaseModel):
    script: str = ""


@app.get("/api/agent-config")
def get_agent_config():
    return {"script": store.get_setting("phone_script", "") or ""}


@app.post("/api/agent-config")
def set_agent_config(cfg: AgentConfig):
    store.set_setting("phone_script", (cfg.script or "").strip())
    return {"ok": True}


@app.delete("/api/leads/{lead_id}")
def delete_lead(lead_id: int):
    store.delete_lead(lead_id)
    return {"ok": True}


@app.post("/api/leads/{lead_id}/call")
def call_lead(lead_id: int, lang: str | None = None, speaker: str | None = None):
    lead = store.get_lead(lead_id)
    if not lead:
        raise HTTPException(404, "lead not found")
    status, sid, error = phone.place_outbound_call(lead, lang=lang, speaker=speaker)
    return {"status": status, "sid": sid, "error": error}


@app.get("/", response_class=HTMLResponse)
def index():
    return INDEX_HTML


# --------------------------------------------------------------------------- #
# Frontend (single page, no build step)
# --------------------------------------------------------------------------- #
INDEX_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Sarvam Live · Voice Agent Demo</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:opsz,wght@12..96,500;12..96,700;12..96,800&family=Inter:wght@400;500;600&family=JetBrains+Mono:wght@400;500&display=swap" rel="stylesheet">
<style>
  :root{
    --bg:#0c1517; --panel:#10211f; --panel-2:#0f1c1e; --line:#1f3a37;
    --ink:#eaf3ef; --muted:#7e9a93; --amber:#e8b04b; --live:#34d39e;
    --user:#163b3a; --amp:0;
  }
  *{box-sizing:border-box}
  html,body{margin:0;height:100%}
  body{
    background:
      radial-gradient(1100px 600px at 75% -10%, #123031 0%, transparent 55%),
      radial-gradient(900px 700px at 10% 110%, #10282a 0%, transparent 60%),
      var(--bg);
    color:var(--ink); font-family:Inter,system-ui,sans-serif;
    -webkit-font-smoothing:antialiased; min-height:100%;
  }
  .wrap{max-width:1060px;margin:0 auto;padding:28px 22px 64px}
  header{display:flex;align-items:center;justify-content:space-between;gap:16px;flex-wrap:wrap}
  .brand{display:flex;align-items:center;gap:12px}
  .dot{width:11px;height:11px;border-radius:50%;background:var(--live);box-shadow:0 0 0 0 rgba(52,211,158,.6);animation:beat 2.4s infinite}
  @keyframes beat{0%{box-shadow:0 0 0 0 rgba(52,211,158,.55)}70%{box-shadow:0 0 0 9px rgba(52,211,158,0)}100%{box-shadow:0 0 0 0 rgba(52,211,158,0)}}
  .eyebrow{font-family:"JetBrains Mono",monospace;font-size:11px;letter-spacing:.22em;text-transform:uppercase;color:var(--muted)}
  .brand b{font-family:"Bricolage Grotesque",sans-serif;font-weight:800;font-size:18px;letter-spacing:-.01em}
  .stack{display:flex;gap:10px;font-family:"JetBrains Mono",monospace;font-size:11px;color:var(--muted)}
  .chip{border:1px solid var(--line);border-radius:999px;padding:5px 11px}
  .chip.on{color:#06140f;background:var(--live);border-color:var(--live);font-weight:600}

  h1{font-family:"Bricolage Grotesque",sans-serif;font-weight:800;font-size:clamp(30px,5vw,52px);line-height:1.02;letter-spacing:-.025em;margin:34px 0 8px}
  h1 .glow{color:var(--amber)}
  .lede{color:var(--muted);max-width:60ch;font-size:15px;margin:0}

  .grid{display:grid;grid-template-columns:1.15fr .85fr;gap:18px;margin-top:30px}
  @media(max-width:860px){.grid{grid-template-columns:1fr}}
  .card{background:linear-gradient(180deg,var(--panel),var(--panel-2));border:1px solid var(--line);border-radius:18px;padding:20px}
  .label{font-family:"JetBrains Mono",monospace;font-size:11px;letter-spacing:.18em;text-transform:uppercase;color:var(--muted);margin-bottom:12px}

  /* Stage / orb */
  .stage{display:flex;flex-direction:column;align-items:center;justify-content:center;min-height:300px;position:relative}
  .orb{
    --s:calc(168px + (var(--amp) * 120px));
    width:var(--s);height:var(--s);border-radius:50%;
    background:radial-gradient(circle at 38% 32%, #1c5147, #0e2b29 70%);
    box-shadow:0 0 calc(28px + var(--amp)*90px) rgba(52,211,158,calc(.28 + var(--amp)*.5)),
               inset 0 0 60px rgba(0,0,0,.45);
    display:flex;align-items:center;justify-content:center;
    transition:width .06s linear,height .06s linear,box-shadow .06s linear;
  }
  .orb .ring{position:absolute;border-radius:50%;border:1px solid rgba(52,211,158,.28)}
  .orb .ring.r1{width:calc(var(--s) + 26px);height:calc(var(--s) + 26px)}
  .orb .ring.r2{width:calc(var(--s) + 58px);height:calc(var(--s) + 58px);border-color:rgba(232,176,75,.16)}
  .orb .face{font-family:"Bricolage Grotesque",sans-serif;font-weight:700;font-size:14px;color:#cfeee2;opacity:.9;text-align:center;line-height:1.4}
  .state{margin-top:22px;font-family:"JetBrains Mono",monospace;font-size:12px;letter-spacing:.1em;color:var(--muted);min-height:18px;text-align:center}

  .controls{display:flex;flex-direction:column;gap:12px;margin-top:22px;width:100%;max-width:420px}
  .talk{appearance:none;border:none;cursor:pointer;border-radius:14px;padding:16px;font-family:"Bricolage Grotesque",sans-serif;font-weight:700;font-size:16px;color:#06140f;background:var(--amber);transition:transform .08s,filter .15s}
  .talk:hover{filter:brightness(1.05)}
  .talk:active{transform:translateY(1px)}
  .talk.rec{background:#ff5d5d;color:#fff;animation:recpulse 1.1s infinite}
  @keyframes recpulse{50%{filter:brightness(1.18)}}
  .row{display:flex;gap:8px}
  .row input{flex:1;background:#0a1718;border:1px solid var(--line);color:var(--ink);border-radius:11px;padding:12px 13px;font-family:Inter,sans-serif;font-size:14px}
  .row input:focus{outline:none;border-color:var(--live)}
  .row button{background:transparent;border:1px solid var(--line);color:var(--ink);border-radius:11px;padding:0 16px;cursor:pointer;font-size:14px}
  .row button:hover{border-color:var(--live)}

  .field{margin-bottom:14px}
  .field label{display:block;font-size:12px;color:var(--muted);margin-bottom:6px}
  textarea,select{width:100%;background:#0a1718;border:1px solid var(--line);color:var(--ink);border-radius:11px;padding:11px 12px;font-family:Inter,sans-serif;font-size:14px}
  textarea{min-height:84px;resize:vertical;line-height:1.5}
  textarea:focus,select:focus{outline:none;border-color:var(--live)}
  .two{display:grid;grid-template-columns:1fr 1fr;gap:10px}

  .pipe{display:flex;align-items:center;gap:6px;margin-top:6px;flex-wrap:wrap}
  .node{flex:1;min-width:90px;border:1px solid var(--line);border-radius:11px;padding:9px 10px;background:#0b1a1b;transition:.2s}
  .node .n{font-family:"JetBrains Mono",monospace;font-size:10px;letter-spacing:.12em;text-transform:uppercase;color:var(--muted)}
  .node .m{font-size:13px;font-weight:600;margin-top:2px}
  .node .t{font-family:"JetBrains Mono",monospace;font-size:11px;color:var(--live);margin-top:3px;min-height:14px}
  .node.busy{border-color:var(--amber);box-shadow:0 0 0 1px var(--amber) inset}
  .arrow{color:var(--muted);font-size:13px}

  /* Transcript */
  .log{display:flex;flex-direction:column;gap:10px;max-height:340px;overflow:auto;padding-right:4px}
  .msg{padding:11px 13px;border-radius:13px;font-size:14px;line-height:1.45;max-width:88%}
  .msg.u{align-self:flex-end;background:var(--user);border:1px solid #1f4a47}
  .msg.a{align-self:flex-start;background:#0c1c1d;border:1px solid var(--line)}
  .msg .who{font-family:"JetBrains Mono",monospace;font-size:10px;letter-spacing:.14em;text-transform:uppercase;color:var(--muted);margin-bottom:4px}
  .empty{color:var(--muted);font-size:14px;text-align:center;padding:30px 10px}
  .err{color:#ff8d8d;font-size:13px;margin-top:10px;min-height:16px;font-family:"JetBrains Mono",monospace}
  footer{margin-top:34px;color:var(--muted);font-size:12px;text-align:center;font-family:"JetBrains Mono",monospace}
  a{color:var(--amber)}

  /* Leads & follow-ups */
  .leadgrid{display:grid;grid-template-columns:1fr 1.2fr;gap:18px}
  @media(max-width:760px){.leadgrid{grid-template-columns:1fr}}
  .leadlist{display:flex;flex-direction:column;gap:10px;max-height:420px;overflow:auto;padding-right:4px}
  .lead{border:1px solid var(--line);border-radius:12px;padding:11px 13px;background:#0c1c1d}
  .lead .top{display:flex;justify-content:space-between;align-items:center;gap:8px}
  .lead .nm{font-weight:600;font-size:14px}
  .lead .ph{font-family:"JetBrains Mono",monospace;font-size:12px;color:var(--muted)}
  .badge{font-family:"JetBrains Mono",monospace;font-size:10px;letter-spacing:.1em;text-transform:uppercase;padding:3px 7px;border-radius:99px;border:1px solid var(--line);color:var(--muted)}
  .badge.new{color:var(--live);border-color:#1f4a47}
  .badge.contacted{color:var(--amber);border-color:#5a4413}
  .badge.missed{color:#ff8d8d;border-color:#5a1f1f}
  .lead .acts{display:flex;gap:7px;margin-top:9px;flex-wrap:wrap}
  .lead .acts button{padding:7px 11px;font-size:12px;border-radius:9px}
  .lead .acts button.ghost{background:transparent;border:1px solid var(--line);color:var(--ink)}
  .mlog{margin-top:10px;display:flex;flex-direction:column;gap:6px;border-top:1px solid var(--line);padding-top:8px}
  .mrow{font-size:12px;line-height:1.4}
  .mrow .ch{font-family:"JetBrains Mono",monospace;font-size:10px;letter-spacing:.08em;text-transform:uppercase;color:var(--muted);margin-right:6px}
  .mrow .st{font-family:"JetBrains Mono",monospace;font-size:10px;padding:1px 6px;border-radius:99px;border:1px solid var(--line)}
  .mrow .st.sent{color:var(--live);border-color:#1f4a47}
  .mrow .st.not_configured{color:var(--muted)}
  .mrow .st.failed{color:#ff8d8d;border-color:#5a1f1f}
  .mrow .bd{color:#cfe0db;margin-top:2px}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div class="brand"><span class="dot"></span><div><div class="eyebrow">Live voice agent</div><b>Sarvam&nbsp;Live</b></div></div>
    <div class="stack">
      <span class="chip" id="cKey">key&nbsp;…</span>
      <span class="chip">Saaras&nbsp;v3</span>
      <span class="chip" id="cModel">Sarvam</span>
      <span class="chip">Bulbul&nbsp;v3</span>
    </div>
  </header>

  <h1>Talk to it. It <span class="glow">talks back</span>,<br>like a real person on the line.</h1>
  <p class="lede">A real, unscripted conversation running on Sarvam AI. Set the agent's role for your client below, press talk, and speak — it transcribes, reasons and replies out loud in a natural voice.</p>

  <div class="grid">
    <!-- LEFT: live stage -->
    <div class="card">
      <div class="label">Live line</div>
      <div class="stage">
        <div class="orb"><span class="ring r1"></span><span class="ring r2"></span><span class="face" id="face">Ready</span></div>
        <div class="state" id="state">Press talk and say something</div>
      </div>
      <div class="controls">
        <button class="talk" id="talk">🎙  Press to talk</button>
        <div class="row">
          <input id="typed" placeholder="…or type a line and press send" />
          <button id="send">Send</button>
        </div>
        <div class="pipe">
          <div class="node" id="nStt"><div class="n">Listen</div><div class="m">Saaras v3</div><div class="t" id="tStt"></div></div>
          <span class="arrow">→</span>
          <div class="node" id="nLlm"><div class="n">Think</div><div class="m" id="mLlm">Sarvam</div><div class="t" id="tLlm"></div></div>
          <span class="arrow">→</span>
          <div class="node" id="nTts"><div class="n">Speak</div><div class="m">Bulbul v3</div><div class="t" id="tTts"></div></div>
        </div>
        <div class="err" id="err"></div>
      </div>
    </div>

    <!-- RIGHT: setup + transcript -->
    <div class="card">
      <div class="label">Agent setup</div>
      <div class="field">
        <label>What should this agent be? (edit live for each client)</label>
        <textarea id="system">You are Meera, a friendly support agent for a Bengaluru home-services company. Help callers book electricians, plumbers and cleaners, confirm timing, and answer pricing questions.</textarea>
      </div>
      <div class="field">
        <label>Voice (Bulbul v3)</label>
        <select id="speaker">
          <option value="priya">Priya (F)</option>
          <option value="kavya">Kavya (F)</option>
          <option value="ritu">Ritu (F)</option>
          <option value="roopa">Roopa (F)</option>
          <option value="shreya">Shreya (F)</option>
          <option value="aditya">Aditya (M)</option>
          <option value="rahul">Rahul (M)</option>
        </select>
      </div>
      <div class="label" style="margin-top:6px">Transcript</div>
      <div class="log" id="log"><div class="empty" id="empty">Your conversation will appear here.</div></div>
    </div>
  </div>

  <!-- LEADS & FOLLOW-UPS -->
  <div class="card" id="leadsCard" style="margin-top:14px">
    <div class="label">Leads &amp; automated follow-ups</div>
    <p class="lede" style="margin:2px 0 14px">Add a lead, place an AI call, or fire the follow-up sequence — WhatsApp&nbsp;→&nbsp;SMS&nbsp;→&nbsp;Email, drafted by Sarvam and sent automatically once a call ends.</p>
    <div class="field" style="margin-bottom:14px">
      <label>Agent script / context (what the AI should know & do — applies to all calls)</label>
      <textarea id="agentScript" rows="4" style="width:100%;font:inherit;padding:8px;border-radius:8px" placeholder="e.g. You are Meera, admissions counsellor at Bright Future Academy. We offer B.Tech, BBA and BCA. Fees start at 80,000/year. Be warm, answer fee/eligibility/hostel questions, and offer to book a campus visit."></textarea>
      <div style="display:flex;gap:8px;align-items:center;margin-top:6px">
        <button id="saveScript">Save script</button>
        <span id="scriptMsg" class="ph" style="font-size:12px"></span>
      </div>
    </div>
    <div class="leadgrid">
      <div>
        <div class="field"><label>Name</label><input id="lName" placeholder="e.g. Aarav Sharma" /></div>
        <div class="two">
          <div class="field"><label>Phone (+91…)</label><input id="lPhone" placeholder="+919876543210" /></div>
          <div class="field"><label>Email</label><input id="lEmail" placeholder="aarav@example.com" /></div>
        </div>
        <div class="field"><label>Interest / notes</label><input id="lNotes" placeholder="B.Tech CSE admission, fees" /></div>
        <button id="addLead">Add lead</button>
        <div class="err" id="leadErr"></div>
      </div>
      <div>
        <div class="label" style="margin-bottom:6px">Leads</div>
        <div class="leadlist" id="leadList"><div class="empty">No leads yet. Add one on the left.</div></div>
      </div>
    </div>
  </div>

  <footer>Audio &amp; reasoning by Sarvam AI · Saaras v3 → Sarvam → Bulbul v3 · the key stays on your server</footer>
</div>

<script>
const $ = s => document.querySelector(s);
let history = [];           // [{role, content}]
let mediaRecorder = null, chunks = [], recording = false, busy = false;
let audioCtx = null, rafId = null;

// ---- check server key ----
fetch('/health').then(r=>r.json()).then(h=>{
  $('#cKey').textContent = h.key_loaded ? 'key ✓' : 'no key';
  $('#cKey').classList.toggle('on', h.key_loaded);
  $('#cModel').textContent = h.chat_model || 'Sarvam';
  $('#mLlm').textContent = h.chat_model || 'Sarvam';
  if(!h.key_loaded) showErr('Server has no SARVAM_API_KEY. Set it and restart.');
}).catch(()=>{});

function showErr(m){ $('#err').textContent = m || ''; }
function setState(t){ $('#state').textContent = t; }
function setFace(t){ $('#face').textContent = t; }
function setAmp(v){ document.documentElement.style.setProperty('--amp', Math.min(1, v).toFixed(3)); }

function addMsg(role, text){
  $('#empty')?.remove();
  const d = document.createElement('div');
  d.className = 'msg ' + (role==='user'?'u':'a');
  d.innerHTML = '<div class="who">'+(role==='user'?'Caller':'Agent')+'</div>'+escapeHtml(text);
  $('#log').appendChild(d);
  $('#log').scrollTop = $('#log').scrollHeight;
}
function escapeHtml(s){return s.replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));}

function busyNode(id,on){ $(id).classList.toggle('busy', on); }

// ---- audio-reactive orb ----
function getCtx(){ if(!audioCtx) audioCtx = new (window.AudioContext||window.webkitAudioContext)(); return audioCtx; }
function animateFrom(analyser){
  const data = new Uint8Array(analyser.frequencyBinCount);
  const loop = ()=>{
    analyser.getByteFrequencyData(data);
    let sum=0; for(let i=0;i<data.length;i++) sum+=data[i];
    setAmp((sum/data.length)/140);
    rafId = requestAnimationFrame(loop);
  };
  loop();
}
function stopAnimate(){ if(rafId) cancelAnimationFrame(rafId); rafId=null; setAmp(0); }

// ---- recording ----
async function startRec(){
  if(busy) return;
  showErr('');
  let stream;
  try{ stream = await navigator.mediaDevices.getUserMedia({audio:true}); }
  catch(e){ showErr('Mic blocked — type a line instead, it still speaks back.'); return; }

  const ctx = getCtx(); await ctx.resume();
  const src = ctx.createMediaStreamSource(stream);
  const an = ctx.createAnalyser(); an.fftSize = 256; src.connect(an);
  animateFrom(an);

  let mime = 'audio/webm;codecs=opus';
  if(!MediaRecorder.isTypeSupported(mime)) mime = 'audio/webm';
  if(!MediaRecorder.isTypeSupported(mime)) mime = '';
  mediaRecorder = mime ? new MediaRecorder(stream,{mimeType:mime}) : new MediaRecorder(stream);
  chunks = [];
  mediaRecorder.ondataavailable = e => { if(e.data.size) chunks.push(e.data); };
  mediaRecorder.onstop = () => {
    stream.getTracks().forEach(t=>t.stop());
    stopAnimate();
    const blob = new Blob(chunks, {type: mediaRecorder.mimeType || 'audio/webm'});
    sendTurn({audio: blob});
  };
  mediaRecorder.start();
  recording = true;
  $('#talk').classList.add('rec'); $('#talk').textContent = '■  Stop & send';
  setFace('Listening'); setState('Listening… click again to send');
}
function stopRec(){
  if(mediaRecorder && recording){ recording=false; $('#talk').classList.remove('rec'); $('#talk').textContent='🎙  Press to talk'; mediaRecorder.stop(); }
}
$('#talk').onclick = ()=> recording ? stopRec() : startRec();

// ---- text path ----
$('#send').onclick = ()=>{
  const t = $('#typed').value.trim(); if(!t || busy) return;
  $('#typed').value=''; sendTurn({text:t});
};
$('#typed').addEventListener('keydown', e=>{ if(e.key==='Enter') $('#send').click(); });

// ---- one conversation turn ----
async function sendTurn({audio=null, text=null}){
  busy = true; showErr('');
  ['#tStt','#tLlm','#tTts'].forEach(s=>$(s).textContent='');
  setFace('Thinking'); setState('Working…');
  busyNode('#nStt', !!audio); busyNode('#nLlm', true);

  const fd = new FormData();
  if(audio) fd.append('audio', audio, 'turn.webm');
  if(text)  fd.append('text', text);
  fd.append('history', JSON.stringify(history));
  fd.append('system', $('#system').value);
  fd.append('language', 'en-IN');
  fd.append('speaker', $('#speaker').value);

  try{
    const r = await fetch('/api/turn', {method:'POST', body:fd});
    const data = await r.json();
    if(!r.ok) throw new Error(data.detail || 'Request failed');

    addMsg('user', data.user_text);
    addMsg('assistant', data.assistant_text);
    history.push({role:'user', content:data.user_text});
    history.push({role:'assistant', content:data.assistant_text});

    const tm = data.timings||{};
    $('#tStt').textContent = tm.stt? tm.stt+'ms':'';
    $('#tLlm').textContent = tm.llm? tm.llm+'ms':'';
    busyNode('#nStt',false); busyNode('#nLlm',false); busyNode('#nTts',true);

    await speak(data.audio, tm.tts);
  }catch(e){
    showErr(e.message || String(e));
    setFace('Ready'); setState('Press talk and say something');
  }finally{
    busyNode('#nStt',false); busyNode('#nLlm',false); busyNode('#nTts',false);
    busy = false;
  }
}

// ---- play reply + drive orb from it ----
function speak(b64, tms){
  return new Promise(res=>{
    if(!b64){ res(); return; }
    $('#tTts').textContent = tms? tms+'ms':'';
    const audio = new Audio('data:audio/wav;base64,'+b64);
    const ctx = getCtx();
    try{
      const src = ctx.createMediaElementSource(audio);
      const an = ctx.createAnalyser(); an.fftSize = 256;
      src.connect(an); an.connect(ctx.destination);
      ctx.resume();
      setFace('Speaking'); setState('Speaking…');
      animateFrom(an);
    }catch(e){ /* fall back to plain playback */ }
    audio.onended = ()=>{ stopAnimate(); setFace('Ready'); setState('Your turn — press talk'); res(); };
    audio.onerror = ()=>{ stopAnimate(); res(); };
    audio.play().catch(()=>{ stopAnimate(); res(); });
  });
}

// ---- Leads & follow-ups ----
const esc = s => (s||'').replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));

async function loadLeads(){
  let leads = [];
  try{ leads = await (await fetch('/api/leads')).json(); }catch(e){ return; }
  const box = $('#leadList');
  if(!leads.length){ box.innerHTML = '<div class="empty">No leads yet. Add one on the left.</div>'; return; }
  // fetch detail (with messages) for each lead
  const details = await Promise.all(leads.map(l => fetch('/api/leads/'+l.id).then(r=>r.json()).catch(()=>l)));
  box.innerHTML = details.map(renderLead).join('');
}

const CALL_VOICES = [['ritu','Ritu (F) — conversational'],['priya','Priya (F)'],['kavya','Kavya (F)'],
  ['neha','Neha (F)'],['rahul','Rahul (M)'],['amit','Amit (M)'],['dev','Dev (M)']];
const callVoiceSel = {};  // remember per-lead choices across the 8s auto-refresh
function voiceOpts(sel){
  return CALL_VOICES.map(([v,n])=>`<option value="${v}"${v===sel?' selected':''}>${n}</option>`).join('');
}

function renderLead(l){
  const msgs = (l.messages||[]).map(m =>
    `<div class="mrow"><span class="ch">${esc(m.channel)}</span><span class="st ${m.status}">${esc(m.status)}</span><div class="bd">${esc(m.body||'').slice(0,160)}</div></div>`
  ).join('');
  return `<div class="lead">
    <div class="top">
      <div><div class="nm">${esc(l.name)}</div><div class="ph">${esc(l.phone)}${l.email?' · '+esc(l.email):''}</div></div>
      <span class="badge ${esc(l.status)}">${esc(l.status)}</span>
    </div>
    ${l.notes?`<div class="ph" style="margin-top:4px">${esc(l.notes)}</div>`:''}
    <div class="acts">
      <select id="callVoice_${l.id}" title="Voice (male/female)" onchange="callVoiceSel[${l.id}]=this.value">${voiceOpts(callVoiceSel[l.id]||'ritu')}</select>
      <button onclick="callLead(${l.id})">📞 Call now</button>
      <button class="ghost" onclick="followup(${l.id},'new')">Start follow-up</button>
      <button class="ghost" onclick="followup(${l.id},'missed')">Missed-call seq</button>
      <button class="ghost" onclick="delLead(${l.id})" title="Delete lead">🗑️</button>
    </div>
    ${msgs?`<div class="mlog">${msgs}</div>`:''}
  </div>`;
}

$('#addLead').onclick = async () => {
  $('#leadErr').textContent = '';
  const body = {name:$('#lName').value.trim(), phone:$('#lPhone').value.trim(),
                email:$('#lEmail').value.trim(), notes:$('#lNotes').value.trim()};
  if(!body.name || !body.phone){ $('#leadErr').textContent = 'Name and phone are required.'; return; }
  const r = await fetch('/api/leads', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
  if(!r.ok){ $('#leadErr').textContent = 'Could not save lead.'; return; }
  $('#lName').value=$('#lPhone').value=$('#lEmail').value=$('#lNotes').value='';
  loadLeads();
};

async function followup(id, type){
  await fetch('/api/leads/'+id+'/followup?type='+type, {method:'POST'});
  loadLeads();
}
async function delLead(id){
  if(!confirm('Delete this lead?')) return;
  await fetch('/api/leads/'+id, {method:'DELETE'});
  loadLeads();
}
async function callLead(id){
  const speaker = ($('#callVoice_'+id)||{}).value || 'ritu';
  const qs = 'lang=en-IN&speaker='+encodeURIComponent(speaker);
  const r = await fetch('/api/leads/'+id+'/call?'+qs, {method:'POST'});
  const d = await r.json();
  if(d.status !== 'sent') $('#leadErr').textContent = 'Call: '+d.status+(d.error?' — '+d.error:'');
  loadLeads();
}

// ---- Agent script / context ----
async function loadScript(){
  try{ const d = await (await fetch('/api/agent-config')).json(); $('#agentScript').value = d.script||''; }catch(e){}
}
$('#saveScript').onclick = async () => {
  const script = $('#agentScript').value;
  const r = await fetch('/api/agent-config', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({script})});
  $('#scriptMsg').textContent = r.ok ? '✓ Saved — applies to new calls' : 'Could not save';
  setTimeout(()=>{ $('#scriptMsg').textContent=''; }, 4000);
};
loadScript();

loadLeads();
setInterval(loadLeads, 8000);  // reflect follow-up sends as the poller fires
</script>
</body>
</html>
"""

if __name__ == "__main__":
    if not SARVAM_API_KEY:
        print("\n[!] SARVAM_API_KEY is not set. Run:  export SARVAM_API_KEY=sk_your_key\n")
    port = int(os.environ.get("PORT", 8000))
    print(f"  Sarvam Live Demo  ->  http://localhost:{port}   (chat model: {CHAT_MODEL})\n")
    # ws_ping_interval=None: Twilio Media Streams manage their own keepalive and
    # don't reliably pong uvicorn's server-side pings, so the default ping would
    # drop live calls mid-conversation. Disable it and let Twilio drive the socket.
    uvicorn.run(app, host="0.0.0.0", port=port,
                ws_ping_interval=None, ws_ping_timeout=None)
