import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { AnalyticsOverview, PipelineOverview } from "../api/types";
import { PIPELINE_STAGES } from "../api/types";

// Dashboard / Pipeline Intelligence (Stage 4): stage counts, assigned split, and
// lightweight charts (CSS bars + an SVG donut — no chart library, CSP-safe).

const labelStage = (s: string) => s.replace(/_/g, " ");
const COLORS = ["#6d5efc", "#a855f7", "#f59e0b", "#16a34a", "#ef4444", "#94a3b8"];

export function Dashboard() {
  const [pipe, setPipe] = useState<PipelineOverview | null>(null);
  const [overview, setOverview] = useState<AnalyticsOverview | null>(null);

  useEffect(() => {
    api.pipelineOverview().then(setPipe).catch(() => {});
    api.analyticsOverview().then(setOverview).catch(() => {});
  }, []);

  if (!pipe) return <div className="muted" style={{ padding: 24 }}>Loading…</div>;

  const total = pipe.total || 1;
  const maxStage = Math.max(1, ...PIPELINE_STAGES.map((s) => pipe.stages[s] ?? 0));
  const pct = (n: number) => Math.round((n / total) * 100);

  // Build a conic-gradient donut from stage shares.
  let acc = 0;
  const segments = PIPELINE_STAGES.map((s, i) => {
    const share = (pipe.stages[s] ?? 0) / total;
    const from = acc * 360;
    acc += share;
    const to = acc * 360;
    return `${COLORS[i % COLORS.length]} ${from}deg ${to}deg`;
  }).join(", ");

  return (
    <div>
      <h1 className="page-title">Pipeline Intelligence</h1>
      <p className="page-sub">{pipe.total} leads · {pipe.assigned} assigned · {pipe.unassigned} unassigned.</p>

      {/* stage stat cards */}
      <div className="stat-grid">
        {PIPELINE_STAGES.map((s, i) => (
          <div className="stat" key={s}>
            <div className="k">{labelStage(s).toUpperCase()}</div>
            <div className="v" style={{ color: COLORS[i % COLORS.length] }}>{pipe.stages[s] ?? 0}</div>
            <div className="muted" style={{ fontSize: 12 }}>{pct(pipe.stages[s] ?? 0)}%</div>
          </div>
        ))}
      </div>

      {/* top-line totals */}
      <div className="stat-grid" style={{ marginTop: 16 }}>
        <div className="stat"><div className="k">TOTAL LEADS</div><div className="v">{pipe.total}</div></div>
        <div className="stat"><div className="k">IN PIPELINE</div><div className="v" style={{ color: "#16a34a" }}>{pipe.in_pipeline}</div></div>
        <div className="stat"><div className="k">UNASSIGNED</div><div className="v" style={{ color: "#f59e0b" }}>{pipe.unassigned}</div></div>
        {overview && (
          <div className="stat"><div className="k">CONVERSION</div><div className="v">{(overview.rates.conversion * 100).toFixed(1)}%</div></div>
        )}
      </div>

      <div className="cards" style={{ marginTop: 18 }}>
        <div className="card">
          <strong>Stage distribution</strong>
          <div className="donut-wrap">
            <div className="donut" style={{ background: `conic-gradient(${segments})` }} />
            <div className="legend">
              {PIPELINE_STAGES.map((s, i) => (
                <div key={s}><span className="dot-sq" style={{ background: COLORS[i % COLORS.length] }} /> {labelStage(s)} ({pipe.stages[s] ?? 0})</div>
              ))}
            </div>
          </div>
        </div>

        <div className="card">
          <strong>Leads per stage</strong>
          <div className="barchart">
            {PIPELINE_STAGES.map((s, i) => (
              <div className="bar-row" key={s}>
                <span className="bar-label">{labelStage(s)}</span>
                <div className="bar-track">
                  <div className="bar-fill" style={{ width: `${((pipe.stages[s] ?? 0) / maxStage) * 100}%`,
                                                      background: COLORS[i % COLORS.length] }} />
                </div>
                <span className="bar-val">{pipe.stages[s] ?? 0}</span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
