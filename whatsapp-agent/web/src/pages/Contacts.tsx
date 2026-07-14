import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { ContactSummary } from "../api/types";

export function Contacts() {
  const [items, setItems] = useState<ContactSummary[]>([]);
  useEffect(() => {
    api.contacts().then(setItems).catch(() => {});
  }, []);

  return (
    <div>
      <h1 className="page-title">Contacts</h1>
      <p className="page-sub">Leads with consent status, emotion, and intent.</p>
      <table className="grid">
        <thead>
          <tr><th>Contact</th><th>Vertical</th><th>Consent</th><th>Last emotion</th><th>Last intent</th></tr>
        </thead>
        <tbody>
          {items.map((c) => (
            <tr key={c.id}>
              <td>{c.contact_label}</td>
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
