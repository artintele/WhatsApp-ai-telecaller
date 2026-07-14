import { useEffect, useRef, useState } from "react";
import { api, ApiError } from "../api/client";
import type { Citation } from "../api/types";

// Shared sandbox-chat widget used by the Playground page and the AI Config screen.
// Styled as a WhatsApp conversation so the operator sees exactly what a lead would.
// Replies are grounded in the org's KB and NEVER delivered to a customer; a short
// length-scaled delay + "typing…" makes it feel human, not an instant bot.

interface Turn {
  role: "you" | "agent";
  text: string;
  at: string; // HH:MM
  grounded?: boolean;
  citations?: Citation[];
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
const now = () => new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

export function PlaygroundChat({ minHeight = 320, agentName = "Your AI Agent" }: { minHeight?: number; agentName?: string }) {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [typing, setTyping] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const bodyRef = useRef<HTMLDivElement>(null);

  const scrollDown = () =>
    requestAnimationFrame(() => bodyRef.current?.scrollTo({ top: bodyRef.current.scrollHeight }));
  useEffect(() => {
    scrollDown();
  }, [turns, typing]);

  const send = async () => {
    const q = text.trim();
    if (!q || busy) return;
    setText("");
    setError(null);
    // Prior turns become the agent's memory (so it won't re-greet or re-ask).
    const history = turns.map((t) => ({ role: t.role === "you" ? "user" : "assistant", content: t.text }));
    setTurns((t) => [...t, { role: "you", text: q, at: now() }]);
    setBusy(true);
    setTyping(true); // show "typing…" while the reply is being generated
    const started = Date.now();
    try {
      const res = await api.playgroundChat(q, history);
      // Realistic typing time scales with reply length (~30ms/char, ~0.7s–7s), and we
      // subtract the time already spent generating so a short reply stays snappy while a
      // long one genuinely takes longer — instead of a flat delay for everything.
      const target = Math.min(7000, Math.max(700, res.reply.length * 30));
      const remaining = target - (Date.now() - started);
      if (remaining > 0) await sleep(remaining);
      setTyping(false);
      setTurns((t) => [
        ...t,
        { role: "agent", text: res.reply, at: now(), grounded: res.grounded, citations: res.citations },
      ]);
    } catch (e) {
      setTyping(false);
      setError(e instanceof ApiError ? e.message : "Chat failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="wa-chat">
      <div className="wa-head">
        <div className="wa-avatar">{agentName.charAt(0).toUpperCase()}</div>
        <div className="wa-head-info">
          <div className="wa-head-name">{agentName}</div>
          <div className="wa-head-status">{typing ? "typing…" : "online"}</div>
        </div>
        <div className="wa-head-tag">sandbox</div>
      </div>

      <div className="wa-body" ref={bodyRef} style={{ minHeight }}>
        {turns.length === 0 && (
          <div className="wa-hint">
            Type a message like “I'm interested in your product” to see how your AI responds.
          </div>
        )}
        {turns.map((t, i) => (
          <div key={i} className={`wa-msg ${t.role === "you" ? "out" : "in"}`}>
            <div className="wa-text">{t.text}</div>
            {t.role === "agent" && t.citations && t.citations.length > 0 && (
              <div className="wa-cites">
                {t.citations.map((c, j) =>
                  c.source_uri ? (
                    <a key={j} className="wa-cite" href={c.source_uri} target="_blank" rel="noreferrer">
                      {c.title || c.source}
                    </a>
                  ) : (
                    <span key={j} className="wa-cite">{c.title || c.source}</span>
                  ),
                )}
              </div>
            )}
            <div className="wa-meta">
              {t.role === "agent" && (
                <span className={`wa-flag ${t.grounded ? "ok" : "warn"}`}>
                  {t.grounded ? "grounded" : "ungrounded"}
                </span>
              )}
              <span className="wa-time">{t.at}</span>
              {t.role === "you" && <span className="wa-ticks">✓✓</span>}
            </div>
          </div>
        ))}
        {typing && (
          <div className="wa-msg in wa-typing">
            <span></span><span></span><span></span>
          </div>
        )}
      </div>

      {error && <div className="error" style={{ margin: "8px 12px" }}>{error}</div>}

      <div className="wa-composer">
        <textarea
          rows={1}
          value={text}
          placeholder="Type a message"
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              void send();
            }
          }}
        />
        <button className="wa-send" disabled={busy || !text.trim()} onClick={() => void send()} aria-label="Send">
          {busy ? "…" : "➤"}
        </button>
      </div>
    </div>
  );
}
