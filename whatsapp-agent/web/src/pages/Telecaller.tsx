import { useEffect, useRef, useState } from "react";
import {
  startMic,
  downsample,
  encodeWav,
  blobToBase64,
  playBase64Wav,
  type MicSession,
} from "../utils/telecallerAudio";

// AI Telecaller — the voice sibling of the chat Playground. This page drives
// the separate telecaller service (telecaller/, Node) over its HTTP API:
// persona + health, a browser voice demo (speak English or Hindi, it detects
// and replies in your language), and real outbound Twilio calls.
// The service URL is configurable for docker/LAN setups.
const TC_BASE =
  (import.meta.env.VITE_TELECALLER_URL as string | undefined)?.replace(/\/$/, "") ||
  "http://localhost:3000";

type Health = {
  ok: boolean;
  integrations: { sarvam: boolean; gemini: boolean; twilio: boolean; publicUrl: boolean; bridge: boolean };
};
type Agent = { name: string; systemPrompt: string; greeting: string };
type Turn = { role: "user" | "agent"; text: string };
type DemoState = "idle" | "connecting" | "live" | "recording" | "thinking";

const tc = async <T,>(path: string, init?: RequestInit): Promise<T> => {
  const res = await fetch(`${TC_BASE}${path}`, {
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error((data as { error?: string }).error || `HTTP ${res.status}`);
  return data as T;
};

const LANG_LABEL: Record<string, string> = { "en-IN": "English", "hi-IN": "हिंदी" };

export function Telecaller() {
  const [health, setHealth] = useState<Health | null>(null);
  const [offline, setOffline] = useState(false);
  const [agent, setAgent] = useState<Agent | null>(null);
  const [saving, setSaving] = useState(false);
  const [savedAt, setSavedAt] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Browser demo state
  const [demo, setDemo] = useState<DemoState>("idle");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [language, setLanguage] = useState<string | null>(null);
  const historyRef = useRef<{ role: string; text: string }[]>([]);
  const micRef = useRef<MicSession | null>(null);
  const playerRef = useRef<HTMLAudioElement | null>(null);

  // Phone call state
  const [phone, setPhone] = useState("");
  const [purpose, setPurpose] = useState("");
  const [calling, setCalling] = useState(false);
  const [callNote, setCallNote] = useState<string | null>(null);

  // Live call events (SSE from the telecaller — real Twilio calls)
  const [events, setEvents] = useState<string[]>([]);

  useEffect(() => {
    tc<Health>("/api/health")
      .then((h) => {
        setHealth(h);
        setOffline(false);
      })
      .catch(() => setOffline(true));
    tc<Agent>("/api/agent").then(setAgent).catch(() => {});
  }, []);

  useEffect(() => {
    // Live transcript/status feed for real phone calls.
    const es = new EventSource(`${TC_BASE}/api/events`);
    es.onmessage = (e) => {
      try {
        const evt = JSON.parse(e.data) as { type?: string; who?: string; text?: string; status?: string; detail?: string };
        const line =
          evt.type === "transcript"
            ? `${evt.who === "user" ? "🧑 Caller" : "🤖 Agent"}: ${evt.text}`
            : `[${evt.status}] ${evt.detail ?? ""}`;
        setEvents((prev) => [...prev.slice(-49), line]);
      } catch {
        /* keep-alive */
      }
    };
    es.onerror = () => {
      /* telecaller offline — the health banner already says so */
    };
    return () => es.close();
  }, []);

  const saveAgent = async () => {
    if (!agent) return;
    setSaving(true);
    setError(null);
    try {
      setAgent(await tc<Agent>("/api/agent", { method: "POST", body: JSON.stringify(agent) }));
      setSavedAt(Date.now());
    } catch (e) {
      setError(e instanceof Error ? e.message : "Save failed");
    } finally {
      setSaving(false);
    }
  };

  const startDemo = async () => {
    setError(null);
    setDemo("connecting");
    setTurns([]);
    try {
      const g = await tc<{ reply: string; audioBase64: string | null; history: { role: string; text: string }[]; language?: string }>(
        "/api/web-demo/greeting"
      );
      historyRef.current = g.history;
      if (g.language) setLanguage(g.language);
      setTurns([{ role: "agent", text: g.reply }]);
      setDemo("live");
      if (playerRef.current) await playBase64Wav(g.audioBase64, playerRef.current);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not start the demo (are Sarvam/Gemini keys set?)");
      setDemo("idle");
    }
  };

  const endDemo = () => {
    micRef.current?.cancel();
    micRef.current = null;
    historyRef.current = [];
    setTurns([]);
    setLanguage(null);
    setDemo("idle");
  };

  const pressMic = async () => {
    if (demo !== "live") return;
    try {
      micRef.current = await startMic();
      setDemo("recording");
    } catch (e) {
      setError(e instanceof Error ? `Mic error: ${e.message}` : "Mic error");
    }
  };

  const releaseMic = async () => {
    const mic = micRef.current;
    micRef.current = null;
    if (!mic || demo !== "recording") return;
    setDemo("thinking");
    const samples = await mic.stop();
    if (!samples) {
      setDemo("live"); // too short — keep listening
      return;
    }
    try {
      const wav = encodeWav(downsample(samples, mic.sampleRate, 16000), 16000);
      const b64 = await blobToBase64(wav);
      const data = await tc<{
        transcript: string;
        reply: string;
        audioBase64: string | null;
        history: { role: string; text: string }[];
        language?: string;
      }>("/api/web-demo", {
        method: "POST",
        body: JSON.stringify({ audioBase64: b64, history: historyRef.current, language }),
      });
      if (!data.transcript) {
        setDemo("live");
        return;
      }
      historyRef.current = data.history;
      if (data.language) setLanguage(data.language);
      setTurns((t) => [...t, { role: "user", text: data.transcript }, { role: "agent", text: data.reply }]);
      setDemo("live");
      if (playerRef.current) await playBase64Wav(data.audioBase64, playerRef.current);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Pipeline failed");
      setDemo("live");
    }
  };

  const placeCall = async () => {
    setCalling(true);
    setCallNote(null);
    setError(null);
    try {
      const r = await tc<{ ok: boolean; sid: string; to: string }>("/api/call", {
        method: "POST",
        body: JSON.stringify({ to: phone.trim(), ...(purpose ? { purpose } : {}) }),
      });
      setCallNote(`Calling ${r.to}… (${r.sid})`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Call failed");
    } finally {
      setCalling(false);
    }
  };

  const chip = (label: string, on: boolean | undefined) => (
    <span className="chip" style={{ opacity: on ? 1 : 0.45 }}>
      {on ? "✅" : "◌"} {label}
    </span>
  );

  return (
    <div>
      <h1 className="page-title">AI Telecaller</h1>
      <p className="page-sub">
        Bilingual voice agent — greets in English, follows the caller into Hindi automatically.
        Works with the WhatsApp automations through the Voice Bridge (call outcomes fire your Triggers).
      </p>

      {offline && (
        <div className="error" style={{ marginBottom: 16 }}>
          Telecaller service is not reachable at {TC_BASE}. Start it with <code>npm start</code> in{" "}
          <code>telecaller/</code> (or <code>docker compose up</code>), then reload.
        </div>
      )}
      {error && <div className="error" style={{ marginBottom: 16 }}>{error}</div>}

      {!offline && (
        <>
          <div className="card" style={{ marginBottom: 16 }}>
            <h3>Service status</h3>
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 8 }}>
              {chip("Sarvam (voice)", health?.integrations.sarvam)}
              {chip("Gemini (brain)", health?.integrations.gemini)}
              {chip("Twilio (calls)", health?.integrations.twilio)}
              {chip("Public URL", health?.integrations.publicUrl)}
              {chip("WhatsApp bridge", health?.integrations.bridge)}
              <span className="chip">🗣 English + हिंदी · auto-detect</span>
            </div>
          </div>

          <div className="card" style={{ marginBottom: 16 }}>
            <h3>Voice demo <span className="chip">no phone needed</span></h3>
            <p className="page-sub" style={{ margin: "6px 0 12px" }}>
              Start a call, hold the mic, and speak <strong>English or Hindi</strong> — the agent
              detects your language each turn and replies in it.
              {language && <> Active language: <strong>{LANG_LABEL[language] ?? language}</strong></>}
            </p>
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
              {demo === "idle" ? (
                <button className="btn-primary" onClick={() => void startDemo()}>▶ Start call</button>
              ) : (
                <>
                  <button
                    className="btn-primary"
                    disabled={demo === "connecting" || demo === "thinking"}
                    onMouseDown={() => void pressMic()}
                    onMouseUp={() => void releaseMic()}
                    onMouseLeave={() => demo === "recording" && void releaseMic()}
                    onTouchStart={(e) => {
                      e.preventDefault();
                      void pressMic();
                    }}
                    onTouchEnd={() => void releaseMic()}
                  >
                    {demo === "recording" ? "● Recording — release to send" : demo === "thinking" ? "…thinking" : "🎤 Hold to talk"}
                  </button>
                  <button className="btn-ghost" onClick={endDemo}>End</button>
                </>
              )}
            </div>
            {turns.length > 0 && (
              <div style={{ marginTop: 14, display: "grid", gap: 8 }}>
                {turns.map((t, i) => (
                  <div key={i} className="bubble" style={{ justifySelf: t.role === "user" ? "end" : "start", maxWidth: "70%" }}>
                    <strong>{t.role === "user" ? "You" : agent?.name || "Agent"}:</strong> {t.text}
                  </div>
                ))}
              </div>
            )}
            <audio ref={playerRef} hidden />
          </div>

          <div className="cards" style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 16, alignItems: "start" }}>
            <div className="card">
              <h3>Agent persona</h3>
              {agent ? (
                <>
                  <label className="cfg-label">Name</label>
                  <input className="field" value={agent.name} onChange={(e) => setAgent({ ...agent, name: e.target.value })} />
                  <label className="cfg-label">System prompt</label>
                  <textarea
                    className="field"
                    rows={8}
                    value={agent.systemPrompt}
                    onChange={(e) => setAgent({ ...agent, systemPrompt: e.target.value })}
                  />
                  <label className="cfg-label">Greeting (blank = built-in greeting for the starting language)</label>
                  <input
                    className="field"
                    value={agent.greeting}
                    placeholder="Built-in English greeting"
                    onChange={(e) => setAgent({ ...agent, greeting: e.target.value })}
                  />
                  <div style={{ display: "flex", gap: 10, alignItems: "center", marginTop: 10 }}>
                    <button className="btn-primary" disabled={saving} onClick={() => void saveAgent()}>
                      {saving ? "Saving…" : "Save agent"}
                    </button>
                    {savedAt && <span className="chip">saved ✓</span>}
                  </div>
                </>
              ) : (
                <p>Loading…</p>
              )}
            </div>

            <div style={{ display: "grid", gap: 16 }}>
              <div className="card">
                <h3>Real phone call <span className="chip">Twilio</span></h3>
                <label className="cfg-label">Number to call (E.164)</label>
                <input className="field" placeholder="+9198XXXXXXXX" value={phone} onChange={(e) => setPhone(e.target.value)} />
                <label className="cfg-label">Purpose (optional — shapes the opening)</label>
                <select className="field" value={purpose} onChange={(e) => setPurpose(e.target.value)}>
                  <option value="">— none —</option>
                  <option value="sales_demo">Sales demo</option>
                  <option value="education_enquiry">Education enquiry</option>
                  <option value="appointment_confirm">Appointment confirm</option>
                  <option value="support_callback">Support callback</option>
                  <option value="nurture">Nurture</option>
                </select>
                <button
                  className="btn-primary"
                  style={{ marginTop: 10 }}
                  disabled={calling || !health?.integrations.twilio}
                  onClick={() => void placeCall()}
                >
                  {calling ? "Placing…" : "📞 Place call"}
                </button>
                {!health?.integrations.twilio && (
                  <p className="page-sub" style={{ marginTop: 8 }}>
                    Needs Twilio credentials + <code>PUBLIC_URL</code> in <code>telecaller/.env</code>.
                  </p>
                )}
                {callNote && <p style={{ marginTop: 8 }}>{callNote}</p>}
              </div>

              <div className="card">
                <h3>Live call feed</h3>
                <p className="page-sub" style={{ margin: "6px 0 10px" }}>
                  Transcript + status of real phone calls, as they happen.
                </p>
                <div style={{ maxHeight: 220, overflowY: "auto", display: "grid", gap: 6, fontSize: 13 }}>
                  {events.length === 0 ? <span style={{ opacity: 0.6 }}>No call activity yet.</span> : events.map((l, i) => <div key={i}>{l}</div>)}
                </div>
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
