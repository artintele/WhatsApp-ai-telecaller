import { useEffect, useState } from "react";
import { api, ApiError } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import type { TemplateOut } from "../api/types";

const statusClass = (s: string) =>
  s === "APPROVED" ? "green" : s === "PENDING" ? "yellow" : s === "REJECTED" || s === "DISABLED" ? "red" : "grey";
const pct = (x: number) => `${(x * 100).toFixed(2)}%`;

export function Templates() {
  const { operator } = useAuth();
  const isAdmin = operator?.role === "owner" || operator?.role === "admin";

  const [items, setItems] = useState<TemplateOut[]>([]);
  const [name, setName] = useState("");
  const [language, setLanguage] = useState("en");
  const [category, setCategory] = useState("MARKETING");
  const [bodyText, setBodyText] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const load = () => api.templates().then(setItems).catch(() => {});
  useEffect(() => { load(); }, []);

  const create = async () => {
    if (!name.trim() || !bodyText.trim()) return;
    setSaving(true);
    setError(null);
    try {
      await api.createTemplate({ name: name.trim(), language, category, body_text: bodyText.trim() });
      setName("");
      setBodyText("");
      await load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Create failed");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div>
      <h1 className="page-title">Templates</h1>
      <p className="page-sub">Approval status, quality rating, and block rate per template.</p>

      {isAdmin && (
        <div className="card" style={{ marginBottom: 18 }}>
          <strong>New template</strong>
          <p className="muted" style={{ fontSize: 13, margin: "4px 0 10px" }}>
            Use <code>{"{{1}}"}</code>, <code>{"{{2}}"}</code>… for variables. Submitted templates enter
            PENDING until WhatsApp approves them.
          </p>
          {error && <div className="error" style={{ marginBottom: 10 }}>{error}</div>}
          <div className="form-grid">
            <input placeholder="name (e.g. demo_reminder)" value={name} onChange={(e) => setName(e.target.value)} />
            <select value={language} onChange={(e) => setLanguage(e.target.value)}>
              <option value="en">en</option>
              <option value="hi">hi</option>
              <option value="kn">kn</option>
              <option value="ta">ta</option>
              <option value="te">te</option>
            </select>
            <select value={category} onChange={(e) => setCategory(e.target.value)}>
              <option value="MARKETING">MARKETING</option>
              <option value="UTILITY">UTILITY</option>
              <option value="AUTHENTICATION">AUTHENTICATION</option>
            </select>
          </div>
          <textarea
            style={{ width: "100%", marginTop: 10 }}
            rows={3}
            placeholder="Message body, e.g. Hi {{1}}, your demo is booked for {{2}}."
            value={bodyText}
            onChange={(e) => setBodyText(e.target.value)}
          />
          <button
            className="btn-sm purple"
            style={{ marginTop: 10 }}
            disabled={saving || !name.trim() || !bodyText.trim()}
            onClick={create}
          >
            {saving ? "Submitting…" : "Submit for approval"}
          </button>
        </div>
      )}

      <table className="grid">
        <thead>
          <tr>
            <th>Name</th><th>Lang</th><th>Category</th><th>Approval</th>
            <th>Quality</th><th>Block rate</th><th>Sent</th><th>Delivered</th>
          </tr>
        </thead>
        <tbody>
          {items.map((t) => (
            <tr key={t.id}>
              <td>{t.name}</td>
              <td>{t.language}</td>
              <td>{t.category}</td>
              <td><span className={`st ${statusClass(t.status)}`}>{t.status}</span></td>
              <td>{t.quality_rating ?? "—"}</td>
              <td className={t.block_rate >= 0.05 ? "st red" : ""}>{pct(t.block_rate)}</td>
              <td>{t.sent}</td>
              <td>{t.delivered}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
