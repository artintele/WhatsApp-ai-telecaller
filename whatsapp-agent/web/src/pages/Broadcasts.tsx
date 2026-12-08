import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import type { BroadcastOut, TemplateOut, WsEvent } from "../api/types";
import { useWsEvent } from "../ws/WsContext";

const pct = (x: number) => `${(x * 100).toFixed(1)}%`;

export function Broadcasts() {
  const [items, setItems] = useState<BroadcastOut[]>([]);
  const [templates, setTemplates] = useState<TemplateOut[]>([]);
  const [name, setName] = useState("");
  const [templateId, setTemplateId] = useState("");
  const [vertical, setVertical] = useState("education");

  const load = useCallback(() => api.broadcasts().then(setItems).catch(() => {}), []);
  useEffect(() => {
    load();
    api.templates().then((t) => {
      setTemplates(t);
      const approved = t.find((x) => x.status === "APPROVED");
      if (approved) setTemplateId(approved.id);
    });
  }, [load]);
  useWsEvent((e: WsEvent) => {
    if (e.type === "broadcast_update") load();
  });

  const create = async () => {
    if (!name.trim() || !templateId) return;
    await api.createBroadcast({ name: name.trim(), vertical, template_id: templateId, send_rate_per_minute: 60 });
    setName("");
    await load();
  };

  return (
    <div>
      <h1 className="page-title">Broadcasts</h1>
      <p className="page-sub">Segmented template campaigns · live block-rate · auto-pause on spikes.</p>

      <div className="card" style={{ marginBottom: 18 }}>
        <strong>Compose</strong>
        <div className="form-grid" style={{ marginTop: 10 }}>
          <input placeholder="Campaign name" value={name} onChange={(e) => setName(e.target.value)} />
          <select value={vertical} onChange={(e) => setVertical(e.target.value)}>
            <option value="education">education</option>
            <option value="bfsi">bfsi</option>
          </select>
          <select value={templateId} onChange={(e) => setTemplateId(e.target.value)}>
            <option value="">Select approved template…</option>
            {templates.filter((t) => t.status === "APPROVED").map((t) => (
              <option key={t.id} value={t.id}>{t.name} ({t.language})</option>
            ))}
          </select>
          <button className="btn-sm purple" disabled={!name.trim() || !templateId} onClick={create}>
            Segment & send
          </button>
        </div>
      </div>

      <table className="grid">
        <thead>
          <tr>
            <th>Campaign</th><th>Status</th><th>Recipients</th><th>Sent</th>
            <th>Block rate</th><th>Conversion</th><th></th>
          </tr>
        </thead>
        <tbody>
          {items.map((b) => (
            <tr key={b.id}>
              <td>
                {b.name}
                {b.status === "paused" && <span className="st red" style={{ marginLeft: 8 }}>AUTO-PAUSED</span>}
              </td>
              <td><span className={`st ${b.status === "running" ? "green" : b.status === "paused" ? "red" : "grey"}`}>{b.status}</span></td>
              <td>{b.total_recipients}</td>
              <td>{b.sent}</td>
              <td className={b.rates.block >= 0.05 ? "st red" : ""}>{pct(b.rates.block)}</td>
              <td>{pct(b.rates.conversion)}</td>
              <td>
                <div className="row">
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
    </div>
  );
}
