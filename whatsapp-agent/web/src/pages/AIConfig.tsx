import { useEffect, useState } from "react";
import { api, ApiError } from "../api/client";
import { PlaygroundChat } from "../components/PlaygroundChat";
import type { BusinessProfile, Openers, SectorPack } from "../api/types";

const ROLE_MODES = ["receptionist", "sales", "marketing", "owner"];

// AI Config (the "train your AI" hub): tell the AI about the business and the
// questions it should ask to qualify a lead, then test it live in the Chat
// Playground on the right — exactly the train-and-test loop.

export function AIConfig() {
  const [profile, setProfile] = useState<BusinessProfile>({ qualification_questions: [] });
  const [newQ, setNewQ] = useState("");
  const [sectors, setSectors] = useState<SectorPack[]>([]);
  const [sectorKey, setSectorKey] = useState("");
  const [openers, setOpeners] = useState<Openers | null>(null);
  const [saving, setSaving] = useState(false);
  const [savedAt, setSavedAt] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.onboardingProfile()
      .then((p) => setProfile({ qualification_questions: [], ...p }))
      .catch(() => {});
    api.sectors().then(setSectors).catch(() => {});
    api.openers().then(setOpeners).catch(() => {});
  }, []);

  const applySector = async () => {
    if (!sectorKey) return;
    setError(null);
    try {
      const updated = await api.applySector(sectorKey);
      setProfile({ qualification_questions: [], ...updated });
      api.openers().then(setOpeners).catch(() => {});
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Apply failed");
    }
  };

  const questions = profile.qualification_questions ?? [];
  const setField = (k: keyof BusinessProfile, v: unknown) => setProfile((p) => ({ ...p, [k]: v }));

  const addQuestion = () => {
    const q = newQ.trim();
    if (!q) return;
    setField("qualification_questions", [...questions, q]);
    setNewQ("");
  };
  const removeQuestion = (i: number) =>
    setField("qualification_questions", questions.filter((_, idx) => idx !== i));

  const save = async () => {
    setSaving(true);
    setError(null);
    try {
      const saved = await api.saveOnboardingProfile({
        name: profile.name ?? "",
        details: profile.details ?? "",
        policies: profile.policies ?? "",
        qualification_questions: questions,
        ai_reply_delay_seconds: profile.ai_reply_delay_seconds ?? 0,
        role_mode: profile.role_mode ?? "sales",
        sector: profile.sector ?? null,
        cta: profile.cta ?? null,
        opener: profile.opener ?? null,
      });
      setProfile({ qualification_questions: [], ...saved });
      setSavedAt(Date.now());
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Save failed");
    } finally {
      setSaving(false);
    }
  };

  const charCount = (profile.details ?? "").length;

  return (
    <div>
      <div className="row" style={{ justifyContent: "space-between", alignItems: "center" }}>
        <div>
          <h1 className="page-title">AI Knowledge Base</h1>
          <p className="page-sub">Train the AI about your company, then test it live as a lead would.</p>
        </div>
        <button className="btn-sm purple" disabled={saving} onClick={save}>
          {saving ? "Saving…" : "Save"}
        </button>
      </div>

      {error && <div className="error" style={{ marginBottom: 14 }}>{error}</div>}

      <div className="ai-config">
        {/* Left: business information + qualification questions */}
        <div className="card">
          <strong>Business information</strong>
          <p className="muted" style={{ fontSize: 13, margin: "4px 0 12px" }}>
            Tell the AI about your company so it can represent you accurately.
          </p>

          <label className="cfg-label">Organization name</label>
          <input
            style={{ width: "100%" }}
            value={profile.name ?? ""}
            onChange={(e) => setField("name", e.target.value)}
            placeholder="e.g. RNS Brains"
          />

          <label className="cfg-label" style={{ marginTop: 14 }}>Agent mode</label>
          <select
            style={{ width: "100%" }}
            value={profile.role_mode ?? "sales"}
            onChange={(e) => setField("role_mode", e.target.value)}
          >
            {ROLE_MODES.map((m) => <option key={m} value={m}>{m}</option>)}
          </select>
          <div className="muted" style={{ fontSize: 12, marginTop: 4 }}>
            How the AI behaves: a receptionist routes &amp; books, sales qualifies &amp; closes,
            marketing leads with offers, owner gives decision-level reassurance.
          </div>

          <label className="cfg-label" style={{ marginTop: 14 }}>Sector pack</label>
          <div className="row" style={{ gap: 8 }}>
            <select style={{ flex: 1 }} value={sectorKey} onChange={(e) => setSectorKey(e.target.value)}>
              <option value="">Choose a sector…</option>
              {sectors.map((s) => <option key={s.key} value={s.key}>{s.name}</option>)}
            </select>
            <button className="btn-sm" disabled={!sectorKey} onClick={applySector}>Apply pack</button>
          </div>
          <div className="muted" style={{ fontSize: 12, marginTop: 4 }}>
            Fills the agent mode and qualification questions for your industry. Save to keep.
          </div>

          {openers && (
            <div style={{ marginTop: 14 }}>
              <label className="cfg-label">Opening lines</label>
              {openers.sector_opener && (
                <div className="muted" style={{ fontSize: 13, marginBottom: 6 }}>
                  <strong>Sector:</strong> “{openers.sector_opener}”
                </div>
              )}
              <div className="chips" style={{ flexWrap: "wrap", gap: 6 }}>
                {Object.entries(openers.channels).map(([k, v]) => (
                  <span key={k} className="chip" title={v}>{k.replace(/_/g, " ")}</span>
                ))}
              </div>
              <div className="muted" style={{ fontSize: 12, marginTop: 4 }}>
                The agent's first-turn greeting per channel (hover a chip to preview).
              </div>
            </div>
          )}

          <label className="cfg-label" style={{ marginTop: 14 }}>What does your company do?</label>
          <textarea
            style={{ width: "100%" }}
            rows={7}
            value={profile.details ?? ""}
            onChange={(e) => setField("details", e.target.value)}
            placeholder="Who you are, what you offer, your greeting, tone, and any sales instructions…"
          />
          <div className="muted" style={{ textAlign: "right", fontSize: 12, marginTop: 4 }}>{charCount} chars</div>

          <label className="cfg-label" style={{ marginTop: 14 }}>Policies (optional)</label>
          <textarea
            style={{ width: "100%" }}
            rows={2}
            value={profile.policies ?? ""}
            onChange={(e) => setField("policies", e.target.value)}
            placeholder="Refunds, hours, disclaimers…"
          />

          <label className="cfg-label" style={{ marginTop: 14 }}>AI reply delay (humanize)</label>
          <select
            style={{ width: "100%" }}
            value={profile.ai_reply_delay_seconds ?? 0}
            onChange={(e) => setField("ai_reply_delay_seconds", Number(e.target.value))}
          >
            <option value={0}>Instant</option>
            <option value={3}>3 seconds</option>
            <option value={5}>5 seconds</option>
          </select>
          <div className="muted" style={{ fontSize: 12, marginTop: 4 }}>
            A short pause before the AI replies, so it feels human (applies to live auto-replies).
          </div>

          <div style={{ marginTop: 18 }}>
            <strong>Qualification questions</strong>
            <p className="muted" style={{ fontSize: 13, margin: "4px 0 10px" }}>
              The AI weaves these in to qualify a lead before handing off (e.g. budget, company size, timeline).
            </p>
            <div className="composer" style={{ border: "none", padding: 0 }}>
              <input
                style={{ flex: 1 }}
                value={newQ}
                onChange={(e) => setNewQ(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && addQuestion()}
                placeholder="Add a question, e.g. What's your budget?"
              />
              <button className="btn-sm" disabled={!newQ.trim()} onClick={addQuestion}>Add</button>
            </div>
            <ol className="qual-list">
              {questions.length === 0 && (
                <li className="muted" style={{ listStyle: "none", fontSize: 13 }}>No qualification questions yet.</li>
              )}
              {questions.map((q, i) => (
                <li key={i}>
                  <span>{q}</span>
                  <button className="btn-sm danger" onClick={() => removeQuestion(i)}>Remove</button>
                </li>
              ))}
            </ol>
          </div>

          {savedAt && <div className="muted" style={{ marginTop: 12, fontSize: 13 }}>Saved.</div>}
        </div>

        {/* Right: live chat playground */}
        <div className="card">
          <strong>Chat Playground</strong>
          <p className="muted" style={{ fontSize: 13, margin: "4px 0 10px" }}>
            Test your AI as a lead would. <strong>Save config first</strong> for accurate responses.
          </p>
          <PlaygroundChat minHeight={420} agentName={profile.name?.trim() || "Your AI Agent"} />
        </div>
      </div>
    </div>
  );
}
