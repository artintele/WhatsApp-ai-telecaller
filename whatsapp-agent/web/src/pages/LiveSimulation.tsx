import { useEffect, useRef, useState } from "react";

// Live Simulation — mirrors the standalone /demo page inside the console, but
// from the HOSPITAL's point of view: the client thread renders as the business's
// own WhatsApp (client = incoming, business = outgoing), with the appointments
// book and the doctor's notification feed alongside. Polls the demo state; the
// GET needs no demo key, mutations send X-Demo-Key like the standalone page.

const DEMO_KEY = "demo-key";
const POLL_MS = 1500;

type DemoMsg = { id: string; who: "client" | "business" | "doctor" | "system"; text: string; ts: string | number };
type BookedAppt = { slot: string; phone: string; name?: string | null; via?: string | null; ts?: string | number };
type DemoState = {
  business_name: string;
  location?: string;
  client_phone: string;
  doctor_phone?: string;
  client_thread: DemoMsg[];
  doctor_thread: DemoMsg[];
  appointments: { open: (string | { slot: string })[]; booked: BookedAppt[] };
};

function fmtTime(ts: string | number | undefined): string {
  if (ts == null) return "";
  const d = typeof ts === "number" ? new Date(ts < 1e12 ? ts * 1000 : ts) : new Date(ts);
  if (isNaN(d.getTime())) return "";
  return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function slotLabel(s: string | { slot: string }): string {
  return typeof s === "string" ? s : s.slot;
}

export function LiveSimulation() {
  const [state, setState] = useState<DemoState | null>(null);
  const [offline, setOffline] = useState(false);
  const [flushing, setFlushing] = useState(false);
  const bodyRef = useRef<HTMLDivElement | null>(null);
  const docRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    let stopped = false;
    const poll = async () => {
      try {
        const res = await fetch("/api/demo/state", { credentials: "include" });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = (await res.json()) as DemoState;
        if (!stopped) {
          setState(data);
          setOffline(false);
        }
      } catch {
        if (!stopped) setOffline(true);
      }
    };
    void poll();
    const t = setInterval(() => void poll(), POLL_MS);
    return () => {
      stopped = true;
      clearInterval(t);
    };
  }, []);

  // Keep both feeds pinned to the bottom when the viewer is already near it.
  useEffect(() => {
    for (const el of [bodyRef.current, docRef.current]) {
      if (el && el.scrollHeight - el.scrollTop - el.clientHeight < 120) {
        el.scrollTop = el.scrollHeight;
      }
    }
  }, [state]);

  const flush = async () => {
    setFlushing(true);
    try {
      await fetch("/api/demo/flush", {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json", "X-Demo-Key": DEMO_KEY },
      });
    } catch {
      /* offline — the poll banner already says so */
    } finally {
      setFlushing(false);
    }
  };

  const name = state?.business_name || "Business";
  const open = state?.appointments?.open ?? [];
  const booked = state?.appointments?.booked ?? [];

  return (
    <div>
      <h1 className="page-title">Live Simulation</h1>
      <p className="page-sub">
        The hospital&rsquo;s view of the live demo — patient chat, appointment book, and doctor notifications.
      </p>

      <div className="row" style={{ marginBottom: 16 }}>
        <a className="btn-sm" href="/demo" target="_blank" rel="noreferrer">
          Open standalone demo ↗
        </a>
        <button className="btn-sm danger" onClick={() => void flush()} disabled={flushing}>
          {flushing ? "Flushing…" : "Flush demo"}
        </button>
        {state && (
          <span className="chip">
            Client: {state.client_phone || "—"}
            {state.location ? ` · ${state.location}` : ""}
          </span>
        )}
        {offline && <span className="st red">Demo API unreachable</span>}
      </div>

      <div className="live-sim">
        {/* Hospital's WhatsApp: client thread mirrored (client=in, business=out) */}
        <div className="wa-chat" style={{ minHeight: 560 }}>
          <div className="wa-head">
            <div className="wa-avatar">{(name[0] || "?").toUpperCase()}</div>
            <div className="wa-head-info">
              <div className="wa-head-name">{name}</div>
              <div className="wa-head-status">Business inbox · {state?.client_phone || "no client set"}</div>
            </div>
            <span className="wa-head-tag">Hospital view</span>
          </div>
          <div className="wa-body" ref={bodyRef} style={{ minHeight: 420 }}>
            {(state?.client_thread ?? []).length === 0 && (
              <div className="wa-hint">No messages yet — send one from the standalone demo.</div>
            )}
            {(state?.client_thread ?? []).map((m) =>
              m.who === "system" ? (
                <div key={m.id} className="wa-hint">
                  {m.text}
                </div>
              ) : (
                <div key={m.id} className={`wa-msg ${m.who === "client" ? "in" : "out"}`}>
                  <div className="wa-text">{m.text}</div>
                  <div className="wa-meta">
                    <span className="wa-time">{fmtTime(m.ts)}</span>
                    {m.who !== "client" && <span className="wa-ticks">✓✓</span>}
                  </div>
                </div>
              )
            )}
          </div>
        </div>

        {/* Right column: appointments + doctor notifications */}
        <div className="live-sim-side">
          <div className="card">
            <h3 style={{ fontSize: 18, marginBottom: 10 }}>Appointments</h3>
            <div className="section-label">Open slots ({open.length})</div>
            {open.length === 0 && <p className="muted" style={{ fontSize: 13 }}>No open slots.</p>}
            {open.map((s, i) => (
              <div key={`${slotLabel(s)}-${i}`} className="sim-appt">
                <span>{slotLabel(s)}</span>
                <span className="st grey">open</span>
              </div>
            ))}
            <div className="section-label" style={{ marginTop: 12 }}>
              Booked ({booked.length})
            </div>
            {booked.length === 0 && <p className="muted" style={{ fontSize: 13 }}>Nothing booked yet.</p>}
            {booked.map((b, i) => (
              <div key={`${b.slot}-${i}`} className="sim-appt">
                <span>
                  <strong>{b.slot}</strong>
                  <span className="muted" style={{ fontSize: 12, display: "block" }}>
                    {b.name ? `${b.name} · ` : ""}
                    {b.phone}
                  </span>
                </span>
                <span className="st green">{b.via || "chat"}</span>
              </div>
            ))}
          </div>

          <div className="card">
            <h3 style={{ fontSize: 18, marginBottom: 10 }}>Doctor notifications</h3>
            <div className="sim-doc-feed" ref={docRef}>
              {(state?.doctor_thread ?? []).length === 0 && (
                <p className="muted" style={{ fontSize: 13 }}>No notifications yet.</p>
              )}
              {(state?.doctor_thread ?? []).map((m) => (
                <div key={m.id} className={`sim-doc-msg ${m.who === "doctor" ? "from-doctor" : ""}`}>
                  <span className="sim-doc-who">{m.who === "doctor" ? "Doctor" : m.who === "system" ? "System" : "Agent"}</span>
                  <span className="sim-doc-text">{m.text}</span>
                  <span className="sim-doc-time">{fmtTime(m.ts)}</span>
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
