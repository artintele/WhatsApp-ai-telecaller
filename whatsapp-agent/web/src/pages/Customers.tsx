import { useEffect, useState } from "react";
import { api } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import type { AudienceCategory, ContactSummary } from "../api/types";

// Customers / Neural Leads: every customer record with consent + signals, grouped
// by patient-lifecycle category so they can be targeted by sequences & broadcasts.
export function Customers() {
  const { operator } = useAuth();
  const canEdit = operator?.role === "owner" || operator?.role === "admin";
  const [rows, setRows] = useState<ContactSummary[]>([]);
  const [categories, setCategories] = useState<AudienceCategory[]>([]);
  const [q, setQ] = useState("");
  const [filter, setFilter] = useState("");
  const [err, setErr] = useState("");

  const loadCategories = () => { api.audienceCategories().then(setCategories).catch(() => {}); };
  const loadRows = () => { api.contacts(filter ? { category: filter } : undefined).then(setRows).catch(() => {}); };

  useEffect(loadCategories, []);
  useEffect(loadRows, [filter]);

  const visible = rows.filter((c) => c.contact_label.toLowerCase().includes(q.toLowerCase()));
  const catLabel = (key: string | null) =>
    key ? categories.find((c) => c.key === key)?.label ?? key : "—";

  async function setCategory(id: string, category: string) {
    setErr("");
    try {
      await api.updateContact(id, { category: category || null });
      loadRows();
      loadCategories();
    } catch {
      setErr("Could not update category (admin only).");
    }
  }

  return (
    <div>
      <h1 className="page-title">Customers</h1>
      <p className="page-sub">{rows.length} customer records · grouped by patient-lifecycle category.</p>

      <div className="chip-row" style={{ display: "flex", gap: 8, flexWrap: "wrap", margin: "12px 0" }}>
        <button className={`chip ${filter === "" ? "active" : ""}`} onClick={() => setFilter("")}>
          All
        </button>
        {categories.map((c) => (
          <button key={c.key} className={`chip ${filter === c.key ? "active" : ""}`} title={c.description}
                  onClick={() => setFilter(filter === c.key ? "" : c.key)}>
            {c.label} ({c.count})
          </button>
        ))}
      </div>

      <input className="conv-search" style={{ maxWidth: 360 }} placeholder="Search name or phone…"
             value={q} onChange={(e) => setQ(e.target.value)} />
      {err && <p className="st red" style={{ marginTop: 6 }}>{err}</p>}

      <table className="grid" style={{ marginTop: 12 }}>
        <thead>
          <tr><th>Customer</th><th>Category</th><th>Vertical</th><th>Consent</th><th>Emotion</th><th>Intent</th></tr>
        </thead>
        <tbody>
          {visible.map((c) => (
            <tr key={c.id}>
              <td>{c.contact_label}</td>
              <td>
                {canEdit ? (
                  <select value={c.category ?? ""} onChange={(e) => setCategory(c.id, e.target.value)}>
                    <option value="">— uncategorized —</option>
                    {categories.map((cat) => (
                      <option key={cat.key} value={cat.key}>{cat.label}</option>
                    ))}
                  </select>
                ) : (
                  <span className="st grey">{catLabel(c.category)}</span>
                )}
              </td>
              <td>{c.vertical ?? "—"}</td>
              <td>
                <span className={`st ${c.consent.unsubscribed ? "red" : c.consent.opted_in ? "green" : "grey"}`}>
                  {c.consent.unsubscribed ? "opted out" : c.consent.opted_in ? "opted in" : "unknown"}
                </span>
              </td>
              <td>{c.last_emotion ?? "—"}</td>
              <td>{c.last_intent ?? "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
