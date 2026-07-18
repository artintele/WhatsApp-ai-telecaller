import { useEffect, useState } from "react";
import { api, ApiError } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import type { Automation, AutomationMeta, ScenarioPack } from "../api/types";

// Smart Triggers (Phase 3): a When→Then automation builder. Pick an event (When)
// and an action (Then); the engine fires matching rules as leads move through the
// CRM. Reads are open; create/toggle/delete are admin-only (server also enforces).

// Human labels for the trigger/action vocab the API returns.
const WHEN_LABELS: Record<string, string> = {
  new_lead: "A new lead is created",
  meta_lead: "A lead comes in from Meta Ads",
  stage_changed: "A lead moves to a pipeline stage",
  sequence_ended: "A follow-up sequence finishes",
  call_completed: "A voice call is completed",
  voice_intent: "A voice call signals an intent",
  whatsapp_intent: "A WhatsApp message signals an intent",
};
const THEN_LABELS: Record<string, string> = {
  start_sequence: "Start a follow-up sequence",
  move_stage: "Move the lead to a stage",
  stop_sequence: "Stop the lead's active sequences",
  place_call: "Place a voice call",
  request_callback: "Request a callback",
};
const label = (m: Record<string, string>, k: string) => m[k] ?? k;

function summarize(a: Automation, meta: AutomationMeta | null): string {
  let then = label(THEN_LABELS, a.then);
  if (a.then === "start_sequence" && a.params.sequence_key) {
    const s = meta?.sequences.find((x) => x.key === a.params.sequence_key);
    then = `Start “${s?.name ?? a.params.sequence_key}”`;
  } else if (a.then === "move_stage" && a.params.stage) {
    then = `Move to “${a.params.stage}”`;
  } else if (a.then === "place_call" && a.params.purpose) {
    then = `Place a call (${a.params.purpose.replace(/_/g, " ")})`;
  }
  return `When ${label(WHEN_LABELS, a.when).toLowerCase()} → ${then}`;
}

export function Triggers() {
  const { operator } = useAuth();
  const isAdmin = operator?.role === "owner" || operator?.role === "admin";

  const [rows, setRows] = useState<Automation[]>([]);
  const [meta, setMeta] = useState<AutomationMeta | null>(null);
  const [packs, setPacks] = useState<ScenarioPack[]>([]);
  const [error, setError] = useState<string | null>(null);

  // Builder form state.
  const [name, setName] = useState("");
  const [when, setWhen] = useState("new_lead");
  const [then, setThen] = useState("start_sequence");
  const [sequenceKey, setSequenceKey] = useState("");
  const [stage, setStage] = useState("");
  const [purpose, setPurpose] = useState("");
  const [saving, setSaving] = useState(false);

  const load = () => {
    api.automations().then(setRows).catch(() => {});
    api.scenarioPacks().then(setPacks).catch(() => {});
    api.automationsMeta().then((m) => {
      setMeta(m);
      if (m.sequences[0]) setSequenceKey((k) => k || m.sequences[0].key);
      if (m.stages[0]) setStage((s) => s || m.stages[0]);
      if (m.purposes?.[0]) setPurpose((p) => p || m.purposes[0]);
    }).catch(() => {});
  };
  useEffect(load, []);

  const run = async (fn: () => Promise<unknown>) => {
    setError(null);
    try {
      await fn();
      load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Action failed");
    }
  };

  const create = async () => {
    if (!name.trim()) return;
    const params: Record<string, string> =
      then === "start_sequence" ? { sequence_key: sequenceKey } :
      then === "move_stage" ? { stage } :
      then === "place_call" ? { purpose } : {};
    setSaving(true);
    await run(() => api.createAutomation({ name: name.trim(), when, then, params }));
    setSaving(false);
    setName("");
  };

  return (
    <div>
      <h1 className="page-title">Smart Triggers</h1>
      <p className="page-sub">
        Automate the playbook: when something happens, do something — no human in the loop.
      </p>

      {error && <div className="error" style={{ marginBottom: 14 }}>{error}</div>}

      {packs.length > 0 && (
        <div className="card" style={{ marginBottom: 18 }}>
          <strong>Scenario packs</strong>
          <p className="muted" style={{ fontSize: 13, margin: "4px 0 12px" }}>
            One-click playbooks per industry — they add the sequences and triggers for you.
          </p>
          <div className="cards">
            {packs.map((p) => (
              <div className="card" key={p.key}>
                <div className="row" style={{ justifyContent: "space-between", alignItems: "center" }}>
                  <strong>{p.name}</strong>
                  {p.enabled && <span className="st green">enabled</span>}
                </div>
                <p className="muted" style={{ fontSize: 13, margin: "6px 0 10px" }}>{p.description}</p>
                {isAdmin && (
                  <button className="btn-sm purple" disabled={p.enabled}
                          onClick={() => run(() => api.enableScenarioPack(p.key))}>
                    {p.enabled ? "Enabled" : "Enable"}
                  </button>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="ai-config">
        {/* Left: existing rules */}
        <div className="card">
          <strong>Active triggers</strong>
          <p className="muted" style={{ fontSize: 13, margin: "4px 0 12px" }}>
            Rules run automatically as leads move through your pipeline.
          </p>
          {rows.length === 0 && <div className="muted">No triggers yet.</div>}
          {rows.map((a) => (
            <div className="card" key={a.id} style={{ marginBottom: 10 }}>
              <div className="row" style={{ justifyContent: "space-between", alignItems: "center" }}>
                <strong>{a.name}</strong>
                <span className={`st ${a.enabled ? "green" : "grey"}`}>{a.enabled ? "on" : "off"}</span>
              </div>
              <p className="muted" style={{ fontSize: 13, margin: "6px 0" }}>{summarize(a, meta)}</p>
              {isAdmin && (
                <div className="row" style={{ gap: 8 }}>
                  <button className="btn-sm" onClick={() => run(() => api.toggleAutomation(a.id, !a.enabled))}>
                    {a.enabled ? "Disable" : "Enable"}
                  </button>
                  <button className="btn-sm danger" onClick={() => run(() => api.deleteAutomation(a.id))}>
                    Delete
                  </button>
                </div>
              )}
            </div>
          ))}
        </div>

        {/* Right: builder */}
        <div className="card">
          <strong>New trigger</strong>
          {!isAdmin && (
            <p className="muted" style={{ fontSize: 13, margin: "8px 0" }}>
              Only admins can create triggers.
            </p>
          )}
          {isAdmin && meta && (
            <>
              <label className="cfg-label" style={{ marginTop: 10 }}>Name</label>
              <input
                style={{ width: "100%" }}
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="e.g. Onboard new leads"
              />

              <label className="cfg-label" style={{ marginTop: 14 }}>When…</label>
              <select style={{ width: "100%" }} value={when} onChange={(e) => setWhen(e.target.value)}>
                {meta.triggers.map((t) => (
                  <option key={t} value={t}>{label(WHEN_LABELS, t)}</option>
                ))}
              </select>

              <label className="cfg-label" style={{ marginTop: 14 }}>Then…</label>
              <select style={{ width: "100%" }} value={then} onChange={(e) => setThen(e.target.value)}>
                {meta.actions.map((t) => (
                  <option key={t} value={t}>{label(THEN_LABELS, t)}</option>
                ))}
              </select>

              {then === "start_sequence" && (
                <>
                  <label className="cfg-label" style={{ marginTop: 14 }}>Sequence</label>
                  <select style={{ width: "100%" }} value={sequenceKey} onChange={(e) => setSequenceKey(e.target.value)}>
                    {meta.sequences.length === 0 && <option value="">No sequences — create one first</option>}
                    {meta.sequences.map((s) => (
                      <option key={s.key} value={s.key}>{s.name}</option>
                    ))}
                  </select>
                </>
              )}
              {then === "move_stage" && (
                <>
                  <label className="cfg-label" style={{ marginTop: 14 }}>Stage</label>
                  <select style={{ width: "100%" }} value={stage} onChange={(e) => setStage(e.target.value)}>
                    {meta.stages.map((s) => (
                      <option key={s} value={s}>{s}</option>
                    ))}
                  </select>
                </>
              )}
              {then === "place_call" && (
                <>
                  <label className="cfg-label" style={{ marginTop: 14 }}>Call purpose</label>
                  <select style={{ width: "100%" }} value={purpose} onChange={(e) => setPurpose(e.target.value)}>
                    {(meta.purposes ?? []).map((p) => (
                      <option key={p} value={p}>{p.replace(/_/g, " ")}</option>
                    ))}
                  </select>
                </>
              )}

              <button
                className="btn-sm purple"
                style={{ marginTop: 16 }}
                disabled={saving || !name.trim() || (then === "start_sequence" && !sequenceKey)
                          || (then === "place_call" && !purpose)}
                onClick={create}
              >
                {saving ? "Creating…" : "Create trigger"}
              </button>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
