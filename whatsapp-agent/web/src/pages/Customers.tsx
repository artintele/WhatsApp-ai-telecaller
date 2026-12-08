import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { ContactSummary } from "../api/types";

// Customers / Neural Leads (Stage 6): every customer record with consent + signals.
export function Customers() {
  const [rows, setRows] = useState<ContactSummary[]>([]);
  const [q, setQ] = useState("");

  useEffect(() => { api.contacts().then(setRows).catch(() => {}); }, []);
  const visible = rows.filter((c) => c.contact_label.toLowerCase().includes(q.toLowerCase()));

  return (
    <div>
      <h1 className="page-title">Customers</h1>
      <p className="page-sub">{rows.length} customer records · consent, vertical, and latest signals.</p>
      <input className="conv-search" style={{ maxWidth: 360 }} placeholder="Search name or phone…"
             value={q} onChange={(e) => setQ(e.target.value)} />
      <table className="grid" style={{ marginTop: 12 }}>
        <thead>
          <tr><th>Customer</th><th>Vertical</th><th>Consent</th><th>Emotion</th><th>Intent</th></tr>
        </thead>
        <tbody>
          {visible.map((c) => (
            <tr key={c.id}>
              <td>{c.contact_label}</td>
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
