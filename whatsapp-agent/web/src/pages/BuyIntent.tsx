import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import type { BuyIntentConfig, BuyIntentScoreResult } from "../api/types";

// Buy-intent tuning (Phase 6): an admin sets the per-org threshold that decides
// when an inbound message is "hot" enough to route to a human. The tester scores
// sample text live so you can see what a given threshold would flag before saving.

const PRESETS = [
  "I want to enroll now, how do I pay?",
  "What's the fee? Is there any discount or EMI?",
  "Tell me more about the course details",
  "This service is a fraud, I want a refund",
];

const pct = (x: number) => `${Math.round(x * 100)}%`;

export function BuyIntent() {
  const { operator } = useAuth();
  const isAdmin = operator?.role === "owner" || operator?.role === "admin";

  const [config, setConfig] = useState<BuyIntentConfig | null>(null);
  const [threshold, setThreshold] = useState(0.6);
  const [text, setText] = useState(PRESETS[0]);
  const [result, setResult] = useState<BuyIntentScoreResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const loadConfig = useCallback(
    () =>
      api.buyIntentConfig().then((c) => {
        setConfig(c);
        setThreshold(c.threshold);
      }).catch(() => {}),
    [],
  );
  useEffect(() => {
    loadConfig();
  }, [loadConfig]);

  const test = useCallback(
    (q: string) =>
      api.buyIntentScore(q).then(setResult).catch((e) => setError(e instanceof ApiError ? e.message : "Score failed")),
    [],
  );

  const save = async () => {
    setSaving(true);
    setError(null);
    try {
      const c = await api.saveBuyIntentThreshold(threshold);
      setConfig(c);
      if (result) await test(text); // re-evaluate against the new threshold
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Save failed");
    } finally {
      setSaving(false);
    }
  };

  // Compare against the *unsaved* slider value so the preview reacts as you drag.
  const flagged = result ? result.score >= threshold : false;
  const dirty = config != null && Math.abs(threshold - config.threshold) > 1e-9;

  return (
    <div>
      <h1 className="page-title">Buy-intent tuning</h1>
      <p className="page-sub">
        Set how eagerly the agent flags a hot lead for human handoff. Higher = only the hottest leads; lower = flag sooner.
      </p>

      {error && <div className="error" style={{ marginBottom: 14 }}>{error}</div>}

      <div className="card" style={{ marginBottom: 18, maxWidth: 620 }}>
        <strong>Threshold</strong>
        <div className="row" style={{ alignItems: "center", gap: 14, marginTop: 12 }}>
          <input
            type="range"
            min={0}
            max={1}
            step={0.05}
            value={threshold}
            disabled={!isAdmin}
            style={{ flex: 1 }}
            onChange={(e) => setThreshold(Number(e.target.value))}
          />
          <span className="v" style={{ fontSize: 22, minWidth: 64, textAlign: "right" }}>{pct(threshold)}</span>
          <button className="btn-sm purple" disabled={!isAdmin || saving || !dirty} onClick={save}>
            {saving ? "Saving…" : "Save"}
          </button>
        </div>
        <div className="muted" style={{ fontSize: 13, marginTop: 8 }}>
          {config && <>Saved: <strong>{pct(config.threshold)}</strong> · default {pct(config.default_threshold)}</>}
          {!isAdmin && <> · read-only (admin tunes this)</>}
        </div>
      </div>

      <div className="card" style={{ maxWidth: 620 }}>
        <strong>Test a message</strong>
        <div className="chips" style={{ margin: "8px 0 10px" }}>
          {PRESETS.map((p) => (
            <button key={p} className="chip" onClick={() => { setText(p); void test(p); }} style={{ cursor: "pointer" }}>
              {p.length > 32 ? `${p.slice(0, 32)}…` : p}
            </button>
          ))}
        </div>
        <div className="composer" style={{ border: "none", padding: 0 }}>
          <textarea rows={2} value={text} onChange={(e) => setText(e.target.value)} placeholder="Type a customer message…" />
          <button className="btn-sm" disabled={!text.trim()} onClick={() => void test(text)}>Score</button>
        </div>

        {result && (
          <div style={{ marginTop: 14 }}>
            <div style={{ display: "flex", justifyContent: "space-between", fontSize: 13 }}>
              <span>Buy-intent score</span>
              <strong>{pct(result.score)}</strong>
            </div>
            {/* Score bar with the current (unsaved) threshold marked. */}
            <div style={{ position: "relative", height: 12, background: "#eee", borderRadius: 7, marginTop: 6 }}>
              <div style={{ width: pct(result.score), height: "100%", borderRadius: 7,
                            background: flagged ? "#16a34a" : "#9ca3af" }} />
              <div title={`threshold ${pct(threshold)}`}
                   style={{ position: "absolute", top: -3, bottom: -3, left: pct(threshold), width: 2, background: "#7c3aed" }} />
            </div>
            <div className="chips" style={{ marginTop: 10 }}>
              <span className={`st ${flagged ? "green" : "grey"}`}>
                {flagged ? "would flag → human handoff" : "stays on autopilot"}
              </span>
              <span className="chip emo">{result.emotion}</span>
              <span className="chip lang">{result.intent}</span>
              {result.signals.map((s) => <span key={s} className="chip">{s}</span>)}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
