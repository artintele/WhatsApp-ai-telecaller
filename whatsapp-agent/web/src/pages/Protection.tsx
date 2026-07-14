import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { ProtectionAnalytics } from "../api/types";

// RNS Protection (Stage 6): threat registry — spam / rate-limit / bot defense rollup.
export function Protection() {
  const [data, setData] = useState<ProtectionAnalytics | null>(null);
  useEffect(() => { api.protectionAnalytics().then(setData).catch(() => {}); }, []);

  const summary = (data?.summary ?? {}) as { total?: number; by_kind?: Record<string, number> };
  const byKind = summary.by_kind ?? {};
  const total = summary.total ?? 0;
  return (
    <div>
      <h1 className="page-title">RNS Protection</h1>
      <p className="page-sub">Threat registry — spam detection, rate limiting and bot defense on inbound activity.</p>

      <div className="stat-grid">
        <div className="stat">
          <div className="k">EVENTS MONITORED</div>
          <div className="v" style={{ color: total ? "#ef4444" : "#16a34a" }}>{total}</div>
          <div className="muted" style={{ fontSize: 12 }}>{total ? "flagged & quarantined" : "all clear"}</div>
        </div>
        {Object.entries(byKind).map(([k, v]) => (
          <div className="stat" key={k}>
            <div className="k">{k.replace(/_/g, " ").toUpperCase()}</div>
            <div className="v">{v}</div>
          </div>
        ))}
      </div>

      <div className="section-label" style={{ marginTop: 18 }}>Recent activity</div>
      <table className="grid">
        <thead>
          <tr><th>Kind</th><th>Reason</th><th>IP</th><th>Path</th><th>Score</th><th>When</th></tr>
        </thead>
        <tbody>
          {(data?.recent ?? []).length === 0 && (
            <tr><td colSpan={6} className="muted">No recent threats — all clear.</td></tr>
          )}
          {(data?.recent ?? []).map((e, i) => (
            <tr key={i}>
              <td><span className="chip emo">{e.kind}</span></td>
              <td>{e.reason ?? "—"}</td>
              <td className="muted">{e.ip ?? "—"}</td>
              <td className="muted">{e.path ?? "—"}</td>
              <td>{e.score ?? "—"}</td>
              <td className="muted">{e.occurred_at ?? "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
