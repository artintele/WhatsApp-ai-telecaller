import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import type { NumberOut, WsEvent } from "../api/types";
import { useWsEvent } from "../ws/WsContext";

const qualityClass = (q: string) =>
  q === "GREEN" ? "green" : q === "YELLOW" ? "yellow" : q === "RED" ? "red" : "grey";
const breakerClass = (s: string) => (s === "ok" ? "green" : s === "throttled" ? "yellow" : "red");

export function Deliverability() {
  const [numbers, setNumbers] = useState<NumberOut[]>([]);
  const load = useCallback(() => api.numbers().then(setNumbers).catch(() => {}), []);

  useEffect(() => {
    load();
  }, [load]);
  useWsEvent((e: WsEvent) => {
    if (e.type === "number_update") load();
  });

  return (
    <div>
      <h1 className="page-title">Deliverability</h1>
      <p className="page-sub">Number pool health · quality, messaging tier, warm-up, circuit breaker.</p>
      <div className="cards">
        {numbers.map((n) => (
          <div key={n.id} className="card">
            <div className="row" style={{ justifyContent: "space-between" }}>
              <strong>{n.label ?? n.display_phone}</strong>
              <span className={`st ${qualityClass(n.quality_rating)}`}>{n.quality_rating}</span>
            </div>
            <div className="muted" style={{ fontSize: 13, marginTop: 4 }}>{n.display_phone}</div>
            <table className="grid" style={{ marginTop: 12 }}>
              <tbody>
                <tr><td className="muted">Tier</td><td>{n.messaging_limit_tier ?? "—"}</td></tr>
                <tr><td className="muted">Daily cap</td><td>{n.daily_send_cap ?? "∞"}</td></tr>
                <tr><td className="muted">Warm-up</td><td>{n.warmup.state}{n.warmup.cap != null ? ` · ${n.warmup.cap}/day` : ""}</td></tr>
                <tr>
                  <td className="muted">Breaker</td>
                  <td>
                    <span className={`st ${breakerClass(n.circuit_breaker.state)}`}>{n.circuit_breaker.state}</span>
                    {n.circuit_breaker.reason ? <span className="muted"> · {n.circuit_breaker.reason}</span> : null}
                  </td>
                </tr>
              </tbody>
            </table>
            <div className="row" style={{ marginTop: 12 }}>
              {n.status === "paused" ? (
                <button className="btn-sm purple" onClick={() => api.resumeNumber(n.id).then(load)}>Resume</button>
              ) : (
                <button className="btn-sm danger" onClick={() => api.pauseNumber(n.id).then(load)}>Pause</button>
              )}
              <button className="btn-sm" onClick={() => api.simQualityDip(n.id)}>Simulate quality dip</button>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
