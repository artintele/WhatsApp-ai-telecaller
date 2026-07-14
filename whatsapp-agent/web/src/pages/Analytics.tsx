import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { AnalyticsOverview, TemplateOut } from "../api/types";

const pct = (x: number) => `${(x * 100).toFixed(1)}%`;

export function Analytics() {
  const [overview, setOverview] = useState<AnalyticsOverview | null>(null);
  const [templates, setTemplates] = useState<TemplateOut[]>([]);

  useEffect(() => {
    api.analyticsOverview().then(setOverview).catch(() => {});
    api.templates().then(setTemplates).catch(() => {});
  }, []);

  return (
    <div>
      <h1 className="page-title">Analytics</h1>
      <p className="page-sub">Delivery, read, block/report rates, and conversions.</p>

      {overview && (
        <>
          <div className="cards" style={{ marginBottom: 18 }}>
            <div className="stat"><div className="k">Delivery rate</div><div className="v">{pct(overview.rates.delivery)}</div></div>
            <div className="stat"><div className="k">Read rate</div><div className="v">{pct(overview.rates.read)}</div></div>
            <div className="stat"><div className="k">Block rate</div><div className="v">{pct(overview.rates.block)}</div></div>
            <div className="stat"><div className="k">Report rate</div><div className="v">{pct(overview.rates.report)}</div></div>
            <div className="stat"><div className="k">Conversion</div><div className="v">{pct(overview.rates.conversion)}</div></div>
          </div>
          <div className="card" style={{ marginBottom: 18 }}>
            <strong>Numbers</strong>
            <div className="row" style={{ marginTop: 8 }}>
              <span className="st green">active {overview.numbers.active}</span>
              <span className="st yellow">warming {overview.numbers.warming}</span>
              <span className="st red">paused {overview.numbers.paused}</span>
            </div>
          </div>
        </>
      )}

      <div className="card">
        <strong>Per template</strong>
        <table className="grid" style={{ marginTop: 10 }}>
          <thead>
            <tr><th>Template</th><th>Category</th><th>Sent</th><th>Delivered</th><th>Block rate</th></tr>
          </thead>
          <tbody>
            {templates.map((t) => (
              <tr key={t.id}>
                <td>{t.name}</td>
                <td>{t.category}</td>
                <td>{t.sent}</td>
                <td>{t.delivered}</td>
                <td className={t.block_rate >= 0.05 ? "st red" : ""}>{pct(t.block_rate)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
