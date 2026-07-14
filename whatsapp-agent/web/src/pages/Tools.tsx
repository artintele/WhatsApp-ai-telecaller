import { useEffect, useState } from "react";
import { api, ApiError } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import type { ToolConfig } from "../api/types";

// Tools / Neural Engine (Stage 5): the automation modules that power the CRM, as
// toggleable cards. AI Calling is intentionally absent (separate agent). Email
// Connect carries AWS-SES settings. Toggles/settings are admin-only server-side.

export function Tools() {
  const { operator } = useAuth();
  const isAdmin = operator?.role === "owner" || operator?.role === "admin";
  const [tools, setTools] = useState<ToolConfig[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const load = () => api.tools().then((r) => setTools(r.tools)).catch(() => {});
  useEffect(() => { load(); }, []);

  const patch = async (key: string, body: { enabled?: boolean; settings?: Record<string, string> }) => {
    setBusy(key);
    setError(null);
    try {
      const updated = await api.updateTool(key, body);
      setTools((ts) => ts.map((t) => (t.key === key ? updated : t)));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Update failed");
    } finally {
      setBusy(null);
    }
  };

  return (
    <div>
      <h1 className="page-title">Neural Engine</h1>
      <p className="page-sub">Automation modules that power the CRM. {!isAdmin && "Read-only (admin toggles these)."}</p>

      {error && <div className="error" style={{ marginBottom: 12 }}>{error}</div>}

      <div className="cards">
        {tools.map((t) => (
          <div className="card tool-card" key={t.key}>
            <div className="row" style={{ justifyContent: "space-between", alignItems: "center" }}>
              <strong>{t.title}</strong>
              {!t.external && (
                <button className={`toggle ${t.enabled ? "on" : ""}`} disabled={!isAdmin || busy === t.key}
                        onClick={() => patch(t.key, { enabled: !t.enabled })}><span /></button>
              )}
            </div>
            <p className="muted" style={{ fontSize: 13, margin: "8px 0 0" }}>{t.description}</p>

            {t.key === "email_connect" && t.enabled && (
              <div className="form-grid" style={{ marginTop: 12 }}>
                <input defaultValue={t.settings.from_address ?? ""} placeholder="From address (SES-verified)"
                       disabled={!isAdmin}
                       onBlur={(e) => e.target.value !== (t.settings.from_address ?? "") &&
                         patch(t.key, { settings: { from_address: e.target.value } })} />
                <input defaultValue={t.settings.display_name ?? ""} placeholder="Display name"
                       disabled={!isAdmin}
                       onBlur={(e) => e.target.value !== (t.settings.display_name ?? "") &&
                         patch(t.key, { settings: { display_name: e.target.value } })} />
              </div>
            )}

            <div className="tool-foot">
              {t.external ? (
                <span className="chip">External request</span>
              ) : (
                <span className={`st ${t.enabled ? "green" : "grey"}`}>{t.enabled ? "online" : "offline"}</span>
              )}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
