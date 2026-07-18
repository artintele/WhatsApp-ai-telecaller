import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { AudienceCategory, EnrollmentOut, SequenceOut } from "../api/types";

interface StepDraft {
  offset_hours: number;
  kind: "text" | "template";
  text: string;
  template_name: string;
  template_language: string;
  anchor: boolean; // true => count offset back from the appointment time
}

const emptyStep = (offset = 0): StepDraft => ({
  offset_hours: offset,
  kind: "text",
  text: "",
  template_name: "",
  template_language: "en",
  anchor: false,
});

export function Sequences() {
  const [items, setItems] = useState<SequenceOut[]>([]);
  const [categories, setCategories] = useState<AudienceCategory[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [enrollments, setEnrollments] = useState<EnrollmentOut[]>([]);
  const [name, setName] = useState("");
  const [vertical, setVertical] = useState("healthcare");
  const [category, setCategory] = useState("");
  const [description, setDescription] = useState("");
  const [steps, setSteps] = useState<StepDraft[]>([emptyStep(0)]);
  const [enrollCat, setEnrollCat] = useState("");
  const [flash, setFlash] = useState("");

  const load = () => api.sequences().then(setItems).catch(() => {});
  useEffect(() => {
    load();
    api.audienceCategories().then(setCategories).catch(() => {});
  }, []);
  useEffect(() => {
    if (selected) api.enrollments(selected).then(setEnrollments).catch(() => {});
  }, [selected]);

  const catLabel = (key: string | null) =>
    key ? categories.find((c) => c.key === key)?.label ?? key : "—";

  const setStep = (i: number, patch: Partial<StepDraft>) =>
    setSteps((s) => s.map((step, idx) => (idx === i ? { ...step, ...patch } : step)));
  const addStep = () =>
    setSteps((s) => [...s, emptyStep((s[s.length - 1]?.offset_hours ?? 0) + 24)]);
  const removeStep = (i: number) => setSteps((s) => s.filter((_, idx) => idx !== i));

  const stepValid = (s: StepDraft) =>
    s.kind === "text" ? s.text.trim().length > 0 : s.template_name.trim().length > 0;
  const validSteps = steps.filter(stepValid);
  const canCreate = name.trim().length > 0 && validSteps.length > 0;

  const create = async () => {
    if (!canCreate) return;
    await api.createSequence({
      name: name.trim(),
      vertical,
      category: category || null,
      description: description.trim() || null,
      steps: validSteps.map((s) => ({
        offset_hours: Number(s.offset_hours) || 0,
        anchor: s.anchor ? "appointment" : null,
        ...(s.kind === "text"
          ? { text: s.text.trim(), template_name: null }
          : { template_name: s.template_name.trim(), template_language: s.template_language, text: null }),
      })),
    });
    setName("");
    setCategory("");
    setDescription("");
    setSteps([emptyStep(0)]);
    await load();
  };

  const stop = async (id: string) => {
    await api.stopEnrollment(id);
    if (selected) api.enrollments(selected).then(setEnrollments);
  };

  const selectedSeq = items.find((s) => s.id === selected) || null;

  const runEnrollCategory = async () => {
    if (!selected) return;
    const cat = enrollCat || selectedSeq?.category || "";
    if (!cat) return;
    try {
      const res = await api.enrollCategory(selected, cat);
      setFlash(`Enrolled ${res.enrolled} contact(s) from “${catLabel(cat)}” (${res.skipped} already enrolled).`);
      api.enrollments(selected).then(setEnrollments);
      load();
    } catch {
      setFlash("Could not enroll category (admin only).");
    }
  };

  return (
    <div>
      <h1 className="page-title">Sequences &amp; follow-ups</h1>
      <p className="page-sub">
        Drip follow-ups targeted at a patient-lifecycle category. Enroll a whole category in one
        click, or let a Smart Trigger enroll contacts automatically.
      </p>

      <div className="card" style={{ marginBottom: 18 }}>
        <strong>New follow-up sequence</strong>
        <p className="muted" style={{ fontSize: 13, margin: "4px 0 10px" }}>
          A sequence is a list of timed steps. Positive hours fire after enrollment; use a negative
          value with the <em>appointment</em> anchor for reminders before an appointment (e.g. −24 = T-24h).
          A machine key is generated automatically from the name.
        </p>
        <div className="form-grid" style={{ marginTop: 4 }}>
          <input placeholder="Display name (e.g. Post-op check-in)" value={name} onChange={(e) => setName(e.target.value)} />
          <select value={category} onChange={(e) => setCategory(e.target.value)} title="Audience category">
            <option value="">Audience: (none)</option>
            {categories.map((c) => (
              <option key={c.key} value={c.key}>{c.label}</option>
            ))}
          </select>
          <select value={vertical} onChange={(e) => setVertical(e.target.value)}>
            <option value="healthcare">healthcare</option>
            <option value="education">education</option>
            <option value="bfsi">bfsi</option>
          </select>
        </div>
        <input
          style={{ marginTop: 8, width: "100%" }}
          placeholder="Short description (what this follow-up is for)"
          value={description}
          onChange={(e) => setDescription(e.target.value)}
        />

        <div style={{ marginTop: 12 }}>
          {steps.map((s, i) => (
            <div className="step-row" key={i} style={{ border: "1px solid var(--border,#e5e7f0)", borderRadius: 8, padding: 10, marginBottom: 8 }}>
              <div className="row" style={{ gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                <span className="chip">#{i + 1}</span>
                <input
                  type="number"
                  style={{ width: 100 }}
                  value={s.offset_hours}
                  onChange={(e) => setStep(i, { offset_hours: Number(e.target.value) })}
                  title="Hours relative to enrollment (or to the appointment, if anchored)"
                />
                <span className="muted" style={{ fontSize: 12 }}>hours</span>
                <label className="muted" style={{ fontSize: 12, display: "flex", gap: 4, alignItems: "center" }}>
                  <input type="checkbox" checked={s.anchor} onChange={(e) => setStep(i, { anchor: e.target.checked })} />
                  before appointment
                </label>
                <select value={s.kind} onChange={(e) => setStep(i, { kind: e.target.value as "text" | "template" })}>
                  <option value="text">Free text (in 24h window)</option>
                  <option value="template">Template (out of window)</option>
                </select>
                {steps.length > 1 && (
                  <button className="btn-sm danger" onClick={() => removeStep(i)} style={{ marginLeft: "auto" }}>×</button>
                )}
              </div>
              <div style={{ marginTop: 8 }}>
                {s.kind === "text" ? (
                  <input
                    style={{ width: "100%" }}
                    value={s.text}
                    onChange={(e) => setStep(i, { text: e.target.value })}
                    placeholder="Message text for this step"
                  />
                ) : (
                  <div className="row" style={{ gap: 8 }}>
                    <input
                      style={{ flex: 1 }}
                      value={s.template_name}
                      onChange={(e) => setStep(i, { template_name: e.target.value })}
                      placeholder="Approved template name"
                    />
                    <select value={s.template_language} onChange={(e) => setStep(i, { template_language: e.target.value })} style={{ width: 90 }}>
                      <option value="en">en</option>
                      <option value="hi">hi</option>
                    </select>
                  </div>
                )}
              </div>
            </div>
          ))}
          <div className="row" style={{ gap: 8, marginTop: 4 }}>
            <button className="btn-sm" onClick={addStep}>+ Add step</button>
            <button className="btn-sm purple" disabled={!canCreate} onClick={create}>Create sequence</button>
          </div>
        </div>
      </div>

      <div className="cards">
        {items.map((s) => (
          <button key={s.id} className={`conv-item ${selected === s.id ? "active" : ""}`} onClick={() => { setSelected(s.id); setEnrollCat(s.category || ""); setFlash(""); }} style={{ textAlign: "left" }}>
            <div className="name">
              {s.name} {s.is_active ? "" : "(inactive)"}
              {s.category && <span className="chip" style={{ marginLeft: 6 }}>{catLabel(s.category)}</span>}
            </div>
            {s.description && <div className="meta" style={{ fontStyle: "italic" }}>{s.description}</div>}
            <div className="meta">
              {s.steps_count} steps · active {s.enrollments.active} · done {s.enrollments.completed} · cancelled{" "}
              {s.enrollments.cancelled}
            </div>
          </button>
        ))}
      </div>

      {selected && (
        <div className="card" style={{ marginTop: 18 }}>
          <div className="row" style={{ justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
            <strong>Enrollments</strong>
            <div className="row" style={{ gap: 8, alignItems: "center" }}>
              <span className="muted" style={{ fontSize: 12 }}>Enroll a category:</span>
              <select value={enrollCat} onChange={(e) => setEnrollCat(e.target.value)}>
                <option value="">choose…</option>
                {categories.map((c) => (
                  <option key={c.key} value={c.key}>{c.label} ({c.count})</option>
                ))}
              </select>
              <button className="btn-sm purple" disabled={!(enrollCat || selectedSeq?.category)} onClick={runEnrollCategory}>
                Enroll
              </button>
            </div>
          </div>
          {flash && <p className="muted" style={{ marginTop: 6 }}>{flash}</p>}
          <table className="grid" style={{ marginTop: 10 }}>
            <thead>
              <tr><th>Contact</th><th>State</th><th>Step</th><th>Next run</th><th></th></tr>
            </thead>
            <tbody>
              {enrollments.map((en) => (
                <tr key={en.id}>
                  <td>{en.contact_label ?? en.contact_id}</td>
                  <td><span className={`st ${en.state === "active" ? "green" : "grey"}`}>{en.state}</span></td>
                  <td>{en.current_step}</td>
                  <td className="muted">{en.next_run_at ?? "—"}</td>
                  <td>
                    {en.state === "active" && (
                      <button className="btn-sm danger" onClick={() => stop(en.id)}>Stop</button>
                    )}
                  </td>
                </tr>
              ))}
              {enrollments.length === 0 && (
                <tr><td colSpan={5} className="muted">No enrollments yet — enroll a category above.</td></tr>
              )}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
