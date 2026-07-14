import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "../api/client";
import type { ConversationSummary, TeamMemberAccount, WsEvent } from "../api/types";
import { PIPELINE_STAGES } from "../api/types";
import { useWsEvent } from "../ws/WsContext";
import { parseLeadsCsv } from "../utils/csv";

// Pipeline board (Stage 3): leads as cards grouped into stage columns. Move a lead
// by changing its stage, assign it to a rep, add leads manually or import in bulk.

const labelStage = (s: string) => s.replace(/_/g, " ");

export function Pipeline() {
  const [leads, setLeads] = useState<ConversationSummary[]>([]);
  const [team, setTeam] = useState<TeamMemberAccount[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [showAdd, setShowAdd] = useState(false);
  const [showImport, setShowImport] = useState(false);
  const [name, setName] = useState("");
  const [phone, setPhone] = useState("");
  const [csv, setCsv] = useState("");
  const [importNote, setImportNote] = useState<string | null>(null);

  const preview = csv.trim() ? parseLeadsCsv(csv) : null;

  const load = useCallback(() => api.conversations().then(setLeads).catch(() => {}), []);
  useEffect(() => {
    load();
    api.teamMembers().then(setTeam).catch(() => {});
  }, [load]);
  useWsEvent((e: WsEvent) => {
    if (e.type === "conversation_update" || e.type === "message") load();
  });

  const run = async (fn: () => Promise<unknown>) => {
    setError(null);
    setBusy(true);
    try {
      await fn();
      await load();
      return true;
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Action failed");
      return false;
    } finally {
      setBusy(false);
    }
  };

  const addLead = async () => {
    if (!phone.trim()) return;
    const ok = await run(() => api.createLead({ name: name.trim(), phone: phone.trim() }));
    if (ok) { setName(""); setPhone(""); setShowAdd(false); }
  };

  // Parse a real CSV (auto-detects delimiter, maps name/phone columns, handles
  // multi-column exports like Facebook Lead Ads), then bulk-create the leads.
  const doImport = async () => {
    const { leads: rows, skipped } = parseLeadsCsv(csv);
    if (!rows.length) {
      setError("No valid rows found — make sure the file has a phone-number column.");
      return;
    }
    const ok = await run(() => api.importLeads(rows));
    if (ok) {
      setCsv("");
      setShowImport(false);
      setImportNote(`Imported ${rows.length} lead${rows.length === 1 ? "" : "s"}` +
                    (skipped ? ` · skipped ${skipped} row${skipped === 1 ? "" : "s"} without a phone` : ""));
    }
  };

  const byStage = (stage: string) => leads.filter((l) => l.stage === stage);

  return (
    <div>
      <div className="row" style={{ justifyContent: "space-between", alignItems: "center" }}>
        <div>
          <h1 className="page-title">CRM Pipeline</h1>
          <p className="page-sub">{leads.length} leads · drag through stages, assign, import, broadcast.</p>
        </div>
        <div className="row" style={{ gap: 8 }}>
          <button className="btn-sm" onClick={() => setShowImport((v) => !v)}>Import leads</button>
          <button className="btn-sm purple" onClick={() => setShowAdd((v) => !v)}>Add new lead</button>
        </div>
      </div>

      {error && <div className="error" style={{ marginBottom: 12 }}>{error}</div>}
      {importNote && <div className="st green" style={{ display: "inline-block", marginBottom: 12 }}>{importNote}</div>}

      {showAdd && (
        <div className="card" style={{ marginBottom: 14 }}>
          <div className="form-grid" style={{ maxWidth: "none", gridTemplateColumns: "1fr 1fr auto" }}>
            <input placeholder="Name" value={name} onChange={(e) => setName(e.target.value)} />
            <input placeholder="Phone (e.g. 9198…)" value={phone} onChange={(e) => setPhone(e.target.value)} />
            <button className="btn-sm purple" disabled={busy || !phone.trim()} onClick={addLead}>Create</button>
          </div>
        </div>
      )}
      {showImport && (
        <div className="card" style={{ marginBottom: 14 }}>
          <strong>Import leads</strong>
          <p className="muted" style={{ fontSize: 13, margin: "4px 0 8px" }}>
            Upload a <code>.csv</code> file or paste rows. We auto-detect the columns — a simple
            <code> name,phone</code> file or a full export (e.g. Facebook Lead Ads with
            <code> full_name</code> / <code>phone_number</code>) both work.
          </p>
          <input
            type="file"
            accept=".csv,text/csv"
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (!f) return;
              f.text().then((t) => setCsv(t));   // load into the box so you can review before import
              e.target.value = "";
            }}
          />
          <textarea style={{ width: "100%", marginTop: 8 }} rows={4} value={csv} onChange={(e) => setCsv(e.target.value)}
                    placeholder={"name,phone\nAsha,919812345670\nRohit,919812345671"} />
          {preview && (
            <div className="muted" style={{ fontSize: 13, margin: "4px 0" }}>
              {preview.leads.length > 0 ? (
                <>
                  Detected <strong>{preview.leads.length}</strong> lead{preview.leads.length === 1 ? "" : "s"}
                  {preview.skipped ? ` · ${preview.skipped} row(s) without a phone will be skipped` : ""}.
                  {preview.leads[0] && (
                    <> First: <strong>{preview.leads[0].name || "(no name)"}</strong> — {preview.leads[0].phone}</>
                  )}
                </>
              ) : (
                <span style={{ color: "#c0392b" }}>No phone-number column detected yet.</span>
              )}
            </div>
          )}
          <div style={{ marginTop: 8 }}>
            <button className="btn-sm purple" disabled={busy || !preview || preview.leads.length === 0} onClick={doImport}>
              Import{preview && preview.leads.length ? ` ${preview.leads.length}` : ""}
            </button>
          </div>
        </div>
      )}

      <div className="board">
        {PIPELINE_STAGES.map((stage) => {
          const items = byStage(stage);
          return (
            <div className="board-col" key={stage}>
              <div className="board-col-head">{labelStage(stage)} <span className="badge">{items.length}</span></div>
              {items.map((l) => (
                <div className="lead-card" key={l.id}>
                  <div className="name">{l.contact_label}</div>
                  <div className="meta">
                    {l.last_emotion ?? "—"}{!l.ai_enabled && " · AI off"}
                  </div>
                  <div className="lead-actions">
                    <select value={l.stage} disabled={busy}
                            onChange={(e) => run(() => api.setStage(l.id, e.target.value))}>
                      {PIPELINE_STAGES.map((s) => <option key={s} value={s}>{labelStage(s)}</option>)}
                    </select>
                    <select value={l.assigned_to ?? ""} disabled={busy}
                            onChange={(e) => run(() => api.assignMember(l.id, e.target.value || null))}>
                      <option value="">Unassigned</option>
                      {team.map((m) => <option key={m.id} value={m.username}>{m.name}</option>)}
                    </select>
                  </div>
                </div>
              ))}
              {items.length === 0 && <div className="muted" style={{ fontSize: 12, padding: 6 }}>—</div>}
            </div>
          );
        })}
      </div>
    </div>
  );
}
