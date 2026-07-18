import { useEffect, useState } from "react";
import { api } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import type { AudienceCategory, ContactSummary } from "../api/types";

export function Contacts() {
  const { operator } = useAuth();
  const canEdit = operator?.role === "owner" || operator?.role === "admin";
  const [items, setItems] = useState<ContactSummary[]>([]);
  const [categories, setCategories] = useState<AudienceCategory[]>([]);
  const [filter, setFilter] = useState<string>("");
  const [err, setErr] = useState<string>("");

  function loadCategories() {
    api.audienceCategories().then(setCategories).catch(() => {});
  }
  function loadContacts() {
    api.contacts(filter ? { category: filter } : undefined).then(setItems).catch(() => {});
  }

  useEffect(loadCategories, []);
  useEffect(loadContacts, [filter]);

  function labelFor(key: string | null): string {
    if (!key) return "—";
    return categories.find((c) => c.key === key)?.label ?? key;
  }

  async function setCategory(id: string, category: string) {
    setErr("");
    try {
      await api.updateContact(id, { category: category || null });
      loadContacts();
      loadCategories();
    } catch {
      setErr("Could not update category (admin only).");
    }
  }

  return (
    <div>
      <h1 className="page-title">Contacts</h1>
      <p className="page-sub">
        WhatsApp end-users grouped by patient-lifecycle category. Categories drive who gets
        enrolled in sequences and who receives a broadcast.
      </p>

      {/* Category chips — counts + click to filter */}
      <div className="chip-row" style={{ display: "flex", gap: 8, flexWrap: "wrap", margin: "12px 0" }}>
        <button className={`chip ${filter === "" ? "active" : ""}`} onClick={() => setFilter("")}>
          All ({items.length && filter === "" ? items.length : categories.reduce((a, c) => a + c.count, 0)})
        </button>
        {categories.map((c) => (
          <button
            key={c.key}
            className={`chip ${filter === c.key ? "active" : ""}`}
            title={c.description}
            onClick={() => setFilter(filter === c.key ? "" : c.key)}
          >
            {c.label} ({c.count})
          </button>
        ))}
      </div>

      {err && <p className="st red">{err}</p>}

      <table className="grid">
        <thead>
          <tr>
            <th>Contact</th><th>Category</th><th>Vertical</th><th>Consent</th>
            <th>Last emotion</th><th>Last intent</th>
          </tr>
        </thead>
        <tbody>
          {items.map((c) => (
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
                  <span className="st grey">{labelFor(c.category)}</span>
                )}
              </td>
              <td>{c.vertical ?? "—"}</td>
              <td>
                {c.consent.unsubscribed ? (
                  <span className="st red">unsubscribed</span>
                ) : c.consent.opted_in ? (
                  <span className="st green">opted in</span>
                ) : (
                  <span className="st grey">no consent</span>
                )}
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
