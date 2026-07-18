import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import type { AudienceCategory, BroadcastDetail, BroadcastOut, TemplateOut, WsEvent } from "../api/types";
import { useWsEvent } from "../ws/WsContext";

const pct = (x: number) => `${(x * 100).toFixed(1)}%`;

const MEDIA_TYPES = [
  { key: "none", label: "No attachment" },
  { key: "image", label: "Image / poster" },
  { key: "document", label: "PDF / document" },
  { key: "video", label: "Video" },
  { key: "link", label: "Link (with preview)" },
];

const mediaBadge = (t: string) =>
  t === "image" ? "🖼 image" : t === "document" ? "📄 PDF" : t === "video" ? "🎬 video" : t === "link" ? "🔗 link" : "—";

export function Broadcasts() {
  const [items, setItems] = useState<BroadcastOut[]>([]);
  const [templates, setTemplates] = useState<TemplateOut[]>([]);
  const [categories, setCategories] = useState<AudienceCategory[]>([]);
  const [detail, setDetail] = useState<BroadcastDetail | null>(null);

  const [name, setName] = useState("");
  const [templateId, setTemplateId] = useState("");
  const [vertical, setVertical] = useState("healthcare");
  const [category, setCategory] = useState("");
  const [rate, setRate] = useState(60);
  const [scheduledAt, setScheduledAt] = useState("");
  const [mediaType, setMediaType] = useState("none");
  const [mediaUrl, setMediaUrl] = useState("");
  const [mediaCaption, setMediaCaption] = useState("");
  const [mediaFilename, setMediaFilename] = useState("");
  const [mediaLink, setMediaLink] = useState("");

  const load = useCallback(() => api.broadcasts().then(setItems).catch(() => {}), []);
  useEffect(() => {
    load();
    api.audienceCategories().then(setCategories).catch(() => {});
    api.templates().then((t) => {
      setTemplates(t);
      const approved = t.find((x) => x.status === "APPROVED");
      if (approved) setTemplateId(approved.id);
    });
  }, [load]);
  useWsEvent((e: WsEvent) => {
    if (e.type === "broadcast_update") load();
  });

  const catCount = category ? categories.find((c) => c.key === category)?.count ?? 0 : null;

  const buildMedia = () => {
    if (mediaType === "none") return undefined;
    if (mediaType === "link") return { type: "link", link_url: mediaLink.trim() || null, caption: mediaCaption.trim() || null };
    return {
      type: mediaType,
      url: mediaUrl.trim() || null,
      caption: mediaCaption.trim() || null,
      filename: mediaType === "document" ? mediaFilename.trim() || null : null,
    };
  };

  const mediaValid = mediaType === "none" || (mediaType === "link" ? !!mediaLink.trim() : !!mediaUrl.trim());
  const canSend = !!name.trim() && !!templateId && mediaValid;

  const create = async () => {
    if (!canSend) return;
    await api.createBroadcast({
      name: name.trim(),
      vertical,
      template_id: templateId,
      category: category || null,
      media: buildMedia(),
      send_rate_per_minute: rate,
      scheduled_at: scheduledAt ? new Date(scheduledAt).toISOString() : null,
    });
    setName("");
    setScheduledAt("");
    setMediaType("none");
    setMediaUrl("");
    setMediaCaption("");
    setMediaFilename("");
    setMediaLink("");
    await load();
  };

  return (
    <div>
      <h1 className="page-title">Broadcasts</h1>
      <p className="page-sub">
        Send a campaign to a patient-lifecycle audience — with a poster, PDF, image, or link —
        then open a campaign to see full delivery details.
      </p>

      <div className="card" style={{ marginBottom: 18 }}>
        <strong>Compose campaign</strong>
        <div className="form-grid" style={{ marginTop: 10 }}>
          <input placeholder="Campaign name" value={name} onChange={(e) => setName(e.target.value)} />
          <select value={category} onChange={(e) => setCategory(e.target.value)} title="Audience">
            <option value="">Audience: all opted-in</option>
            {categories.map((c) => (
              <option key={c.key} value={c.key}>{c.label} ({c.count})</option>
            ))}
          </select>
          <select value={vertical} onChange={(e) => setVertical(e.target.value)}>
            <option value="healthcare">healthcare</option>
            <option value="education">education</option>
            <option value="bfsi">bfsi</option>
          </select>
          <select value={templateId} onChange={(e) => setTemplateId(e.target.value)}>
            <option value="">Select approved template…</option>
            {templates.filter((t) => t.status === "APPROVED").map((t) => (
              <option key={t.id} value={t.id}>{t.name} ({t.language})</option>
            ))}
          </select>
        </div>

        {/* Media / attachment */}
        <div className="form-grid" style={{ marginTop: 10 }}>
          <select value={mediaType} onChange={(e) => setMediaType(e.target.value)} title="Attachment type">
            {MEDIA_TYPES.map((m) => (
              <option key={m.key} value={m.key}>{m.label}</option>
            ))}
          </select>
          {mediaType !== "none" && mediaType !== "link" && (
            <input placeholder={mediaType === "document" ? "PDF/document URL" : `${mediaType} URL`} value={mediaUrl} onChange={(e) => setMediaUrl(e.target.value)} />
          )}
          {mediaType === "document" && (
            <input placeholder="File name (e.g. price-list.pdf)" value={mediaFilename} onChange={(e) => setMediaFilename(e.target.value)} />
          )}
          {mediaType === "link" && (
            <input placeholder="Link URL (https://…)" value={mediaLink} onChange={(e) => setMediaLink(e.target.value)} />
          )}
          {mediaType !== "none" && (
            <input placeholder="Caption (optional)" value={mediaCaption} onChange={(e) => setMediaCaption(e.target.value)} />
          )}
        </div>

        <div className="form-grid" style={{ marginTop: 10 }}>
          <label className="muted" style={{ fontSize: 12, display: "flex", flexDirection: "column", gap: 2 }}>
            Send rate / min
            <input type="number" min={1} value={rate} onChange={(e) => setRate(Number(e.target.value))} />
          </label>
          <label className="muted" style={{ fontSize: 12, display: "flex", flexDirection: "column", gap: 2 }}>
            Schedule (optional — leave blank to send now)
            <input type="datetime-local" value={scheduledAt} onChange={(e) => setScheduledAt(e.target.value)} />
          </label>
          <div style={{ alignSelf: "end" }}>
            <button className="btn-sm purple" disabled={!canSend} onClick={create}>
              {scheduledAt ? "Schedule campaign" : "Send campaign"}
            </button>
          </div>
        </div>
        {category && (
          <p className="muted" style={{ fontSize: 12, marginTop: 8 }}>
            Targets ~{catCount} opted-in contact(s) in “{categories.find((c) => c.key === category)?.label}”.
          </p>
        )}
      </div>

      <table className="grid">
        <thead>
          <tr>
            <th>Campaign</th><th>Audience</th><th>Media</th><th>Status</th><th>Recipients</th>
            <th>Sent</th><th>Block rate</th><th></th>
          </tr>
        </thead>
        <tbody>
          {items.map((b) => (
            <tr key={b.id}>
              <td>
                {b.name}
                {b.status === "paused" && <span className="st red" style={{ marginLeft: 8 }}>AUTO-PAUSED</span>}
              </td>
              <td>{b.category ? categories.find((c) => c.key === b.category)?.label ?? b.category : "all"}</td>
              <td>{mediaBadge(b.media?.type ?? "none")}</td>
              <td><span className={`st ${b.status === "running" ? "green" : b.status === "paused" ? "red" : b.status === "scheduled" ? "grey" : "grey"}`}>{b.status}</span></td>
              <td>{b.total_recipients}</td>
              <td>{b.sent}</td>
              <td className={b.rates.block >= 0.05 ? "st red" : ""}>{pct(b.rates.block)}</td>
              <td>
                <div className="row">
                  <button className="btn-sm" onClick={() => api.broadcast(b.id).then(setDetail)}>Details</button>
                  {b.status === "running" && (
                    <button className="btn-sm danger" onClick={() => api.pauseBroadcast(b.id).then(load)}>Pause</button>
                  )}
                  <button className="btn-sm" onClick={() => api.simBlockSpike(b.id)}>Force block spike</button>
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      {detail && <CampaignDetail detail={detail} onClose={() => setDetail(null)} />}
    </div>
  );
}

function CampaignDetail({ detail, onClose }: { detail: BroadcastDetail; onClose: () => void }) {
  const d = detail;
  const stat = (label: string, value: string | number) => (
    <div style={{ minWidth: 110 }}>
      <div className="muted" style={{ fontSize: 12 }}>{label}</div>
      <div style={{ fontSize: 20, fontWeight: 700 }}>{value}</div>
    </div>
  );
  return (
    <div className="modal-backdrop" style={{ position: "fixed", inset: 0, background: "rgba(0,0,0,0.4)", display: "flex", justifyContent: "center", alignItems: "flex-start", padding: "6vh 16px", zIndex: 50 }} onClick={onClose}>
      <div className="card" style={{ maxWidth: 640, width: "100%" }} onClick={(e) => e.stopPropagation()}>
        <div className="row" style={{ justifyContent: "space-between", alignItems: "center" }}>
          <strong style={{ fontSize: 18 }}>{d.name}</strong>
          <button className="btn-sm" onClick={onClose}>✕</button>
        </div>
        <p className="muted" style={{ fontSize: 13, marginTop: 4 }}>
          {d.status} · Audience: {d.audience_label ?? "all opted-in"} · {d.per_template[0]?.name ?? "template"}
        </p>

        <div className="row" style={{ gap: 20, flexWrap: "wrap", marginTop: 14 }}>
          {stat("Recipients", d.total_recipients)}
          {stat("Sent", d.sent)}
          {stat("Delivered", d.delivered)}
          {stat("Read", d.read)}
          {stat("Failed", d.failed)}
        </div>
        <div className="row" style={{ gap: 20, flexWrap: "wrap", marginTop: 14 }}>
          {stat("Delivery rate", pct(d.rates.delivery))}
          {stat("Block rate", pct(d.rates.block))}
          {stat("Report rate", pct(d.rates.report))}
          {stat("Conversion", pct(d.rates.conversion))}
        </div>
        <div className="row" style={{ gap: 20, flexWrap: "wrap", marginTop: 14 }}>
          {stat("Blocked", d.blocked)}
          {stat("Reported", d.reported)}
          {stat("Converted", d.converted)}
        </div>

        {d.media && d.media.type !== "none" && (
          <div style={{ marginTop: 16 }}>
            <div className="muted" style={{ fontSize: 12 }}>Attachment</div>
            <div style={{ marginTop: 4 }}>
              <span className="chip">{d.media.type}</span>{" "}
              {d.media.filename && <span>{d.media.filename} · </span>}
              {(d.media.url || d.media.link_url) && (
                <a href={d.media.url || d.media.link_url || "#"} target="_blank" rel="noreferrer">
                  {d.media.url || d.media.link_url}
                </a>
              )}
              {d.media.caption && <div className="muted" style={{ fontSize: 13, marginTop: 4 }}>“{d.media.caption}”</div>}
            </div>
          </div>
        )}

        <div className="muted" style={{ fontSize: 12, marginTop: 16 }}>
          {d.scheduled_at && <div>Scheduled: {d.scheduled_at}</div>}
          {d.started_at && <div>Started: {d.started_at}</div>}
          {d.completed_at && <div>Completed: {d.completed_at}</div>}
        </div>
      </div>
    </div>
  );
}
