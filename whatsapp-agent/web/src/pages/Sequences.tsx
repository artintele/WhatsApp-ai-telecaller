import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { EnrollmentOut, SequenceOut } from "../api/types";

interface StepDraft {
  offset_hours: number;
  text: string;
}

export function Sequences() {
  const [items, setItems] = useState<SequenceOut[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [enrollments, setEnrollments] = useState<EnrollmentOut[]>([]);
  const [key, setKey] = useState("");
  const [name, setName] = useState("");
  const [vertical, setVertical] = useState("education");
  const [steps, setSteps] = useState<StepDraft[]>([{ offset_hours: 0, text: "" }]);

  const load = () => api.sequences().then(setItems).catch(() => {});
  useEffect(() => {
    load();
  }, []);
  useEffect(() => {
    if (selected) api.enrollments(selected).then(setEnrollments).catch(() => {});
  }, [selected]);

  const setStep = (i: number, patch: Partial<StepDraft>) =>
    setSteps((s) => s.map((step, idx) => (idx === i ? { ...step, ...patch } : step)));
  const addStep = () =>
    setSteps((s) => [...s, { offset_hours: (s[s.length - 1]?.offset_hours ?? 0) + 24, text: "" }]);
  const removeStep = (i: number) => setSteps((s) => s.filter((_, idx) => idx !== i));

  const validSteps = steps.filter((s) => s.text.trim());
  const canCreate = key.trim() && name.trim() && validSteps.length > 0;

  const create = async () => {
    if (!canCreate) return;
    await api.createSequence({
      key: key.trim(),
      name: name.trim(),
      vertical,
      steps: validSteps.map((s) => ({ offset_hours: Number(s.offset_hours) || 0, text: s.text.trim() })),
    });
    setKey("");
    setName("");
    setSteps([{ offset_hours: 0, text: "" }]);
    await load();
  };

  const stop = async (id: string) => {
    await api.stopEnrollment(id);
    if (selected) api.enrollments(selected).then(setEnrollments);
  };

  return (
    <div>
      <h1 className="page-title">Sequences</h1>
      <p className="page-sub">Event-driven follow-up drips and per-contact enrollment state.</p>

      <div className="card" style={{ marginBottom: 18 }}>
        <strong>New sequence</strong>
        <p className="muted" style={{ fontSize: 13, margin: "4px 0 10px" }}>
          A drip is a list of timed messages. Each step fires N hours after enrollment.
        </p>
        <div className="form-grid" style={{ marginTop: 4 }}>
          <input placeholder="key (e.g. pending_payment_nudge)" value={key} onChange={(e) => setKey(e.target.value)} />
          <input placeholder="Display name" value={name} onChange={(e) => setName(e.target.value)} />
          <select value={vertical} onChange={(e) => setVertical(e.target.value)}>
            <option value="education">education</option>
            <option value="bfsi">bfsi</option>
            <option value="healthcare">healthcare</option>
          </select>
        </div>

        <div style={{ marginTop: 12 }}>
          {steps.map((s, i) => (
            <div className="row" key={i} style={{ gap: 8, marginBottom: 8, alignItems: "center" }}>
              <span className="chip">#{i + 1}</span>
              <input
                type="number"
                min={0}
                style={{ width: 110 }}
                value={s.offset_hours}
                onChange={(e) => setStep(i, { offset_hours: Number(e.target.value) })}
                placeholder="hours"
                title="Hours after enrollment"
              />
              <input
                style={{ flex: 1 }}
                value={s.text}
                onChange={(e) => setStep(i, { text: e.target.value })}
                placeholder="Message text for this step"
              />
              {steps.length > 1 && (
                <button className="btn-sm danger" onClick={() => removeStep(i)}>×</button>
              )}
            </div>
          ))}
          <div className="row" style={{ gap: 8, marginTop: 4 }}>
            <button className="btn-sm" onClick={addStep}>+ Add step</button>
            <button className="btn-sm purple" disabled={!canCreate} onClick={create}>Create drip</button>
          </div>
        </div>
      </div>

      <div className="cards">
        {items.map((s) => (
          <button key={s.id} className={`conv-item ${selected === s.id ? "active" : ""}`} onClick={() => setSelected(s.id)} style={{ textAlign: "left" }}>
            <div className="name">{s.name} {s.is_active ? "" : "(inactive)"}</div>
            <div className="meta">
              {s.steps_count} steps · active {s.enrollments.active} · done {s.enrollments.completed} · cancelled{" "}
              {s.enrollments.cancelled}
            </div>
          </button>
        ))}
      </div>

      {selected && (
        <div className="card" style={{ marginTop: 18 }}>
          <strong>Enrollments</strong>
          <table className="grid" style={{ marginTop: 10 }}>
            <thead>
              <tr><th>Contact</th><th>State</th><th>Step</th><th>Next run</th><th></th></tr>
            </thead>
            <tbody>
              {enrollments.map((en) => (
                <tr key={en.id}>
                  <td>{en.contact_id}</td>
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
                <tr><td colSpan={5} className="muted">No enrollments.</td></tr>
              )}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
