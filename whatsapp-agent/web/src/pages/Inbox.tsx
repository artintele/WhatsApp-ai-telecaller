import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type { ReplyBody } from "../api/client";
import type {
  ConversationDetail,
  ConversationSummary,
  MessageOut,
  NumberOut,
  WsEvent,
} from "../api/types";
import { PIPELINE_STAGES } from "../api/types";
import { useWsEvent } from "../ws/WsContext";

// Varied inbound messages for the "Simulate incoming" demo button — different intents
// and languages so the AI's grounded reply changes each time.
const SIM_MESSAGES = [
  "Hi, what are the fees?",
  "Abhi tak reply nahi aaya, kitni fees hai?",
  "Can I book a demo for tomorrow?",
  "Do you have any discounts available?",
  "I'm interested — please call me back",
  "What are your timings and location?",
  "Is admission still open for this year?",
  "Can I talk to a human agent please?",
];

function turn(m: MessageOut): { cls: string; label: string } {
  if (m.direction === "inbound") return { cls: "inbound", label: "Contact" };
  if (m.sent_by?.startsWith("human")) return { cls: "human", label: `Human (${m.sent_by.split(":")[1] ?? "op"})` };
  return { cls: "ai", label: "AI" };
}

function renderBody(m: MessageOut): React.ReactNode {
  if ((m.type === "payment_link" || m.type === "location" || m.type === "media") && m.body) {
    return (
      <a href={m.body} target="_blank" rel="noreferrer">
        {m.type === "payment_link" ? "💳 Payment link" : m.type === "location" ? "📍 Location" : "📎 Media"}
      </a>
    );
  }
  return m.body;
}

// A conversation is "awaiting our reply" if the contact's last inbound is newer than
// our last outbound (or we've never replied).
const awaitingReply = (c: ConversationSummary): boolean =>
  !!c.last_inbound_at && (!c.last_outbound_at || c.last_inbound_at > c.last_outbound_at);
const needsAttention = (c: ConversationSummary): boolean =>
  c.state === "handoff" || c.last_emotion === "frustrated" || c.last_emotion === "distress";

const labelStage = (s: string) => s.replace(/_/g, " ");
type Kind = "text" | "media" | "payment_link" | "location";
type Filter = "all" | "unread" | "needs";

export function Inbox() {
  const [list, setList] = useState<ConversationSummary[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [detail, setDetail] = useState<ConversationDetail | null>(null);
  const [filter, setFilter] = useState<Filter>("all");
  const [search, setSearch] = useState("");
  const [numbers, setNumbers] = useState<NumberOut[]>([]);

  const [kind, setKind] = useState<Kind>("text");
  const [text, setText] = useState("");
  const [mediaUrl, setMediaUrl] = useState("");
  const [amount, setAmount] = useState("");
  const [description, setDescription] = useState("");
  const [locationLabel, setLocationLabel] = useState("");
  const [busy, setBusy] = useState(false);
  const [peerTyping, setPeerTyping] = useState<string | null>(null);
  const typingOff = useRef<ReturnType<typeof setTimeout> | null>(null);

  const loadList = useCallback(() => api.conversations().then(setList).catch(() => {}), []);
  const loadDetail = useCallback((id: string) => api.conversation(id).then(setDetail).catch(() => {}), []);

  useEffect(() => {
    loadList();
    api.numbers().then(setNumbers).catch(() => {});
  }, [loadList]);
  useEffect(() => {
    if (selected) loadDetail(selected);
    setPeerTyping(null);
  }, [selected, loadDetail]);

  useWsEvent(
    (e: WsEvent) => {
      if (e.type === "message" || e.type === "conversation_update") {
        loadList();
        if (selected) loadDetail(selected);
      } else if (e.type === "typing") {
        const p = e.payload as { conversation_id?: string; operator?: string; state?: string };
        if (p.conversation_id === selected) setPeerTyping(p.state === "off" ? null : p.operator ?? "operator");
      }
    },
    [selected],
  );

  const counts = {
    all: list.length,
    unread: list.filter(awaitingReply).length,
    needs: list.filter(needsAttention).length,
  };
  const visible = list
    .filter((c) => (filter === "unread" ? awaitingReply(c) : filter === "needs" ? needsAttention(c) : true))
    .filter((c) => c.contact_label.toLowerCase().includes(search.toLowerCase()));

  const onComposerInput = (v: string) => {
    setText(v);
    if (!selected) return;
    void api.typing(selected, "on").catch(() => {});
    if (typingOff.current) clearTimeout(typingOff.current);
    typingOff.current = setTimeout(() => selected && void api.typing(selected, "off").catch(() => {}), 2000);
  };

  const buildBody = (): ReplyBody | null => {
    if (kind === "text") return text.trim() ? { kind, text: text.trim() } : null;
    if (kind === "media") return mediaUrl.trim() ? { kind, text: text.trim(), media_url: mediaUrl.trim() } : null;
    if (kind === "payment_link") {
      const rupees = Number(amount);
      return rupees > 0 ? { kind, amount: Math.round(rupees * 100), description: description.trim() || "payment" } : null;
    }
    return locationLabel.trim() ? { kind, location_label: locationLabel.trim() } : null;
  };

  const send = async () => {
    const body = buildBody();
    if (!selected || !body) return;
    setBusy(true);
    try {
      await api.reply(selected, body);
      if (selected) void api.typing(selected, "off").catch(() => {});
      setText(""); setMediaUrl(""); setAmount(""); setDescription(""); setLocationLabel("");
      await loadDetail(selected);
    } finally {
      setBusy(false);
    }
  };

  const refresh = async () => { if (selected) { await loadDetail(selected); await loadList(); } };
  const toggleAi = async () => { if (selected && detail) { await api.setAi(selected, !detail.ai_enabled); await refresh(); } };
  const takeover = async () => { if (selected) { await api.takeover(selected); await refresh(); } };
  const handback = async () => { if (selected) { await api.handback(selected); await refresh(); } };
  const changeStage = async (stage: string) => { if (selected) { await api.setStage(selected, stage); await refresh(); } };
  const simulate = async () => {
    if (!selected) return;
    const msg = SIM_MESSAGES[Math.floor(Math.random() * SIM_MESSAGES.length)];
    await api.simInbound(selected, msg);
  };

  const connected = numbers[0];
  const canSend = !busy && buildBody() !== null;

  return (
    <div>
      <h1 className="page-title">WhatsApp Inbox</h1>
      <div className="inbox3">
        {/* Left: conversation list */}
        <div className="conv-list">
          {connected && (
            <div className="number-badge"><span className="pip on" /> {connected.display_phone}</div>
          )}
          <input className="conv-search" placeholder="Search name, phone, message…"
                 value={search} onChange={(e) => setSearch(e.target.value)} />
          <div className="inbox-tabs">
            {(["all", "unread", "needs"] as Filter[]).map((f) => (
              <button key={f} className={filter === f ? "active" : ""} onClick={() => setFilter(f)}>
                {f === "all" ? "All" : f === "unread" ? "Unread" : "Needs reply"} <span className="badge">{counts[f]}</span>
              </button>
            ))}
          </div>
          {visible.length === 0 && <div className="muted" style={{ padding: 12, fontSize: 13 }}>No conversations</div>}
          {visible.map((c) => (
            <button key={c.id} className={`conv-item ${selected === c.id ? "active" : ""}`} onClick={() => setSelected(c.id)}>
              <div className="name">
                {c.contact_label}
                {!c.ai_enabled && <span className="chip emo" style={{ marginLeft: 6 }}>AI off</span>}
              </div>
              <div className="meta">
                {labelStage(c.stage)} · {c.window_open ? "window open" : "window closed"}
                {c.last_emotion ? ` · ${c.last_emotion}` : ""}
              </div>
            </button>
          ))}
        </div>

        {/* Middle: thread */}
        <div className="thread">
          {!detail ? (
            <div style={{ padding: 24 }} className="muted">No conversation selected. Pick a chat to view the thread and take over from the AI.</div>
          ) : (
            <>
              <div className="thread-head">
                <div><strong>{detail.contact_label}</strong> <span className="muted">· {detail.vertical}</span></div>
                <div className="row" style={{ alignItems: "center", gap: 10 }}>
                  <span className="muted" style={{ fontSize: 12 }}>AI AGENT</span>
                  <button className={`toggle ${detail.ai_enabled ? "on" : ""}`} onClick={toggleAi}
                          title="AI autopilot for this conversation"><span /></button>
                  <button className="btn-sm" onClick={simulate}>Simulate incoming</button>
                </div>
              </div>
              <div className="thread-body">
                {detail.messages.map((m) => {
                  const t = turn(m);
                  return (
                    <div key={m.id} className={`bubble ${t.cls}`}>
                      <div className="turn">{t.label}</div>
                      <div>{renderBody(m)}</div>
                      {(m.language || m.emotion) && (
                        <div className="chips">
                          {m.language && <span className="chip lang">{m.language}</span>}
                          {m.emotion && <span className="chip emo">{m.emotion}</span>}
                        </div>
                      )}
                    </div>
                  );
                })}
                {peerTyping && <div className="muted" style={{ fontSize: 13, padding: "4px 2px" }}>{peerTyping} is typing…</div>}
              </div>
              <div className="composer-wrap">
                <div className="row" style={{ gap: 8, marginBottom: 8 }}>
                  {detail.state !== "handoff"
                    ? <button className="btn-sm" onClick={takeover}>Take over</button>
                    : <button className="btn-sm" onClick={handback}>Hand back to AI</button>}
                  <select value={kind} onChange={(e) => setKind(e.target.value as Kind)}>
                    <option value="text">Text</option>
                    <option value="media">Media</option>
                    <option value="payment_link">Payment link</option>
                    <option value="location">Location</option>
                  </select>
                </div>
                <div className="composer">
                  {kind === "text" && (
                    <textarea rows={2} value={text} onChange={(e) => onComposerInput(e.target.value)}
                              placeholder="Type a message to take over…" />
                  )}
                  {kind === "media" && (
                    <div style={{ flex: 1, display: "grid", gap: 6 }}>
                      <input value={mediaUrl} onChange={(e) => setMediaUrl(e.target.value)} placeholder="Media URL" />
                      <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Caption (optional)" />
                    </div>
                  )}
                  {kind === "payment_link" && (
                    <div style={{ flex: 1, display: "grid", gap: 6 }}>
                      <input type="number" min="1" value={amount} onChange={(e) => setAmount(e.target.value)} placeholder="Amount (₹)" />
                      <input value={description} onChange={(e) => setDescription(e.target.value)} placeholder="Description" />
                    </div>
                  )}
                  {kind === "location" && (
                    <input style={{ flex: 1 }} value={locationLabel} onChange={(e) => setLocationLabel(e.target.value)} placeholder="Location label" />
                  )}
                  <button className="btn-sm purple" disabled={!canSend} onClick={send}>Send</button>
                </div>
              </div>
            </>
          )}
        </div>

        {/* Right: contact info panel */}
        <div className="info-panel">
          {!detail ? (
            <div className="muted" style={{ fontSize: 13 }}>—</div>
          ) : (
            <>
              <div className="info-name">{detail.contact_label}</div>
              <label className="cfg-label" style={{ marginTop: 14 }}>AI Auto Reply</label>
              <button className={`toggle ${detail.ai_enabled ? "on" : ""}`} onClick={toggleAi}><span /></button>

              <label className="cfg-label" style={{ marginTop: 16 }}>Pipeline stage</label>
              <select value={detail.stage} onChange={(e) => changeStage(e.target.value)} style={{ width: "100%" }}>
                {PIPELINE_STAGES.map((s) => <option key={s} value={s}>{labelStage(s)}</option>)}
              </select>

              <label className="cfg-label" style={{ marginTop: 16 }}>Window</label>
              <div className="info-val">{detail.window_open ? "open (24h)" : "closed"}</div>
              <label className="cfg-label" style={{ marginTop: 12 }}>State</label>
              <div className="info-val">{detail.state}</div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
