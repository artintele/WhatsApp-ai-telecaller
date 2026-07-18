import { useEffect, useMemo, useState } from "react";
import { api } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import type { ContentAsset, PlaybookDetail, PlaybookOut, PlaybookRunOut, PlaybookVocab } from "../api/types";

interface StepDraft {
  offset_hours: number;
  anchor: boolean;
  kind: "text" | "template" | "content";
  text: string;
  template_name: string;
  template_language: string;
  contentId: string;
}
interface TrackDraft {
  role: string;
  steps: StepDraft[];
}

const emptyStep = (): StepDraft => ({
  offset_hours: 0, anchor: false, kind: "text", text: "",
  template_name: "", template_language: "en", contentId: "",
});

export function Playbooks() {
  const { operator } = useAuth();
  const canEdit = operator?.role === "owner" || operator?.role === "admin";
  const [vocab, setVocab] = useState<PlaybookVocab>({ events: [], roles: [] });
  const [content, setContent] = useState<ContentAsset[]>([]);
  const [items, setItems] = useState<PlaybookOut[]>([]);
  const [detail, setDetail] = useState<PlaybookDetail | null>(null);
  const [runs, setRuns] = useState<PlaybookRunOut[]>([]);

  // builder
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [event, setEvent] = useState("appointment_booked");
  const [tracks, setTracks] = useState<TrackDraft[]>([{ role: "patient", steps: [emptyStep()] }]);
  const [flash, setFlash] = useState("");
  const [brief, setBrief] = useState("");
  const [drafting, setDrafting] = useState(false);

  const load = () => api.playbooks().then(setItems).catch(() => {});
  useEffect(() => {
    load();
    api.playbookVocab().then(setVocab).catch(() => {});
    api.content().then(setContent).catch(() => {});
  }, []);
  useEffect(() => {
    if (detail) api.playbookRuns(detail.id).then(setRuns).catch(() => {});
  }, [detail]);

  const roleLabel = useMemo(
    () => (k: string) => vocab.roles.find((r) => r.key === k)?.label ?? k,
    [vocab],
  );
  const eventLabel = useMemo(
    () => (k: string) => vocab.events.find((e) => e.key === k)?.label ?? k,
    [vocab],
  );

  // builder mutations
  const setTrack = (ti: number, patch: Partial<TrackDraft>) =>
    setTracks((ts) => ts.map((t, i) => (i === ti ? { ...t, ...patch } : t)));
  const setStep = (ti: number, si: number, patch: Partial<StepDraft>) =>
    setTracks((ts) => ts.map((t, i) => i !== ti ? t : {
      ...t, steps: t.steps.map((s, j) => (j === si ? { ...s, ...patch } : s)),
    }));
  const addTrack = () => setTracks((ts) => [...ts, { role: "doctor", steps: [emptyStep()] }]);
  const removeTrack = (ti: number) => setTracks((ts) => ts.filter((_, i) => i !== ti));
  const addStep = (ti: number) =>
    setTracks((ts) => ts.map((t, i) => (i === ti ? { ...t, steps: [...t.steps, emptyStep()] } : t)));
  const removeStep = (ti: number, si: number) =>
    setTracks((ts) => ts.map((t, i) => i !== ti ? t : { ...t, steps: t.steps.filter((_, j) => j !== si) }));

  const stepValid = (s: StepDraft) =>
    s.kind === "text" ? s.text.trim() : s.kind === "template" ? s.template_name.trim() : s.contentId;
  const canCreate = name.trim() && tracks.some((t) => t.steps.some(stepValid));

  const mediaFor = (s: StepDraft) => {
    const a = content.find((c) => c.id === s.contentId);
    return a ? { type: a.kind, title: a.title, url: a.url, caption: a.caption, content_id: a.id } : null;
  };

  const draftWithAI = async () => {
    if (!brief.trim()) return;
    setDrafting(true);
    setFlash("");
    try {
      const d = await api.draftPlaybook(brief.trim());
      setName(d.name);
      setDescription(d.description ?? "");
      setEvent(d.trigger_event);
      setTracks(d.tracks.map((t) => ({
        role: t.role,
        steps: (t.steps.length ? t.steps : [{ offset_hours: 0, anchor: false }]).map((s) => ({
          offset_hours: s.offset_hours ?? 0,
          anchor: !!s.anchor,
          kind: s.media?.content_id ? "content" : s.template_name ? "template" : "text",
          text: s.text ?? "",
          template_name: s.template_name ?? "",
          template_language: s.template_language ?? "en",
          contentId: s.media?.content_id ?? "",
        })),
      })));
      setFlash("Drafted — review and edit below, then Create playbook.");
    } catch {
      setFlash("Could not draft (admin only).");
    } finally {
      setDrafting(false);
    }
  };

  const create = async () => {
    if (!canCreate) return;
    await api.createPlaybook({
      name: name.trim(),
      description: description.trim() || null,
      trigger_event: event,
      tracks: tracks.map((t) => ({
        role: t.role,
        steps: t.steps.filter(stepValid).map((s) => ({
          offset_hours: Number(s.offset_hours) || 0,
          anchor: s.anchor,
          ...(s.kind === "text"
            ? { text: s.text.trim(), template_name: null }
            : s.kind === "template"
            ? { template_name: s.template_name.trim(), template_language: s.template_language, text: null }
            : { text: s.text.trim() || null, media: mediaFor(s) }),
        })),
      })).filter((t) => t.steps.length > 0),
    });
    setName(""); setDescription(""); setTracks([{ role: "patient", steps: [emptyStep()] }]);
    await load();
  };

  const simulate = async (pb: PlaybookOut) => {
    // A one-click demo: instantiate with a sample patient + doctor, anchored 2 days out.
    const anchor = new Date(Date.now() + 2 * 864e5);
    anchor.setHours(15, 0, 0, 0);
    try {
      await api.simulatePlaybook(pb.id, {
        anchor_at: anchor.toISOString(),
        parties: [
          { role: "patient", label: "Sample patient", wa_id: "910000000001" },
          { role: "doctor", label: "Dr. Sample", wa_id: "910000000002" },
          { role: "caregiver", label: "Caregiver", wa_id: "910000000003" },
          { role: "billing", label: "Billing", wa_id: "910000000004" },
          { role: "staff", label: "Front desk", wa_id: "910000000005" },
        ],
      });
      setFlash(`Simulated “${pb.name}” — open it to see the coordinated timeline.`);
      const d = await api.playbook(pb.id);
      setDetail(d);
      load();
    } catch {
      setFlash("Could not simulate (admin only).");
    }
  };

  return (
    <div>
      <h1 className="page-title">Playbooks</h1>
      <p className="page-sub">
        Event-anchored, multi-party follow-ups. One event (e.g. an appointment is booked) drives a
        coordinated set of messages to <em>every</em> party — patient, doctor, billing — each on its
        own schedule. You author the steps; the system schedules and sends them.
      </p>

      {canEdit && (
        <div className="card" style={{ marginBottom: 18 }}>
          <strong>New playbook</strong>

          {/* AI draft: describe the follow-ups in plain English -> pre-fill the builder */}
          <div style={{ background: "rgba(110,86,207,0.06)", border: "1px solid rgba(110,86,207,0.25)",
                        borderRadius: 10, padding: 10, margin: "10px 0" }}>
            <div className="muted" style={{ fontSize: 12, marginBottom: 6 }}>
              ✨ Describe the follow-up in plain English and let AI draft it (you can edit before saving).
            </div>
            <div className="row" style={{ gap: 8, alignItems: "flex-start" }}>
              <textarea
                style={{ flex: 1, minHeight: 44 }}
                placeholder="e.g. When someone enquires about knee surgery from our ad, welcome them, share a reel and brochure, then invite them for a consultation."
                value={brief}
                onChange={(e) => setBrief(e.target.value)}
              />
              <button className="btn-sm purple" disabled={!brief.trim() || drafting} onClick={draftWithAI}>
                {drafting ? "Drafting…" : "Draft with AI"}
              </button>
            </div>
          </div>

          <div className="form-grid" style={{ marginTop: 10 }}>
            <input placeholder="Playbook name" value={name} onChange={(e) => setName(e.target.value)} />
            <select value={event} onChange={(e) => setEvent(e.target.value)} title="Trigger event">
              {vocab.events.map((ev) => <option key={ev.key} value={ev.key}>{ev.label}</option>)}
            </select>
          </div>
          <input style={{ marginTop: 8, width: "100%" }} placeholder="Description (optional)"
                 value={description} onChange={(e) => setDescription(e.target.value)} />

          {tracks.map((t, ti) => (
            <div key={ti} style={{ border: "1px solid var(--border,#e5e7f0)", borderRadius: 10, padding: 12, marginTop: 12 }}>
              <div className="row" style={{ gap: 8, alignItems: "center" }}>
                <strong style={{ fontSize: 13 }}>Party:</strong>
                <select value={t.role} onChange={(e) => setTrack(ti, { role: e.target.value })}>
                  {vocab.roles.map((r) => <option key={r.key} value={r.key}>{r.label}</option>)}
                </select>
                {tracks.length > 1 && (
                  <button className="btn-sm danger" style={{ marginLeft: "auto" }} onClick={() => removeTrack(ti)}>Remove party</button>
                )}
              </div>
              {t.steps.map((s, si) => (
                <div key={si} className="row" style={{ gap: 8, marginTop: 8, alignItems: "center", flexWrap: "wrap" }}>
                  <span className="chip">#{si + 1}</span>
                  <input type="number" style={{ width: 90 }} value={s.offset_hours}
                         onChange={(e) => setStep(ti, si, { offset_hours: Number(e.target.value) })} title="Hours offset" />
                  <span className="muted" style={{ fontSize: 12 }}>hrs</span>
                  <label className="muted" style={{ fontSize: 12, display: "flex", gap: 4, alignItems: "center" }}>
                    <input type="checkbox" checked={s.anchor} onChange={(e) => setStep(ti, si, { anchor: e.target.checked })} />
                    from event anchor
                  </label>
                  <select value={s.kind} onChange={(e) => setStep(ti, si, { kind: e.target.value as StepDraft["kind"] })}>
                    <option value="text">Text</option>
                    <option value="template">Template</option>
                    <option value="content">Content (reel/brochure)</option>
                  </select>
                  {s.kind === "text" && (
                    <input style={{ flex: 1, minWidth: 180 }} placeholder="Message text" value={s.text}
                           onChange={(e) => setStep(ti, si, { text: e.target.value })} />
                  )}
                  {s.kind === "template" && (
                    <input style={{ flex: 1, minWidth: 180 }} placeholder="Template name" value={s.template_name}
                           onChange={(e) => setStep(ti, si, { template_name: e.target.value })} />
                  )}
                  {s.kind === "content" && (
                    <>
                      <select style={{ minWidth: 200 }} value={s.contentId} onChange={(e) => setStep(ti, si, { contentId: e.target.value })}>
                        <option value="">Pick content…</option>
                        {content.map((c) => <option key={c.id} value={c.id}>{c.kind}: {c.title}</option>)}
                      </select>
                      <input style={{ flex: 1, minWidth: 140 }} placeholder="Caption text (optional)" value={s.text}
                             onChange={(e) => setStep(ti, si, { text: e.target.value })} />
                    </>
                  )}
                  {t.steps.length > 1 && <button className="btn-sm danger" onClick={() => removeStep(ti, si)}>×</button>}
                </div>
              ))}
              <button className="btn-sm" style={{ marginTop: 8 }} onClick={() => addStep(ti)}>+ Add step</button>
            </div>
          ))}
          <div className="row" style={{ gap: 8, marginTop: 12 }}>
            <button className="btn-sm" onClick={addTrack}>+ Add party</button>
            <button className="btn-sm purple" disabled={!canCreate} onClick={create}>Create playbook</button>
          </div>
        </div>
      )}

      {flash && <p className="muted">{flash}</p>}

      <div className="cards">
        {items.map((pb) => (
          <div key={pb.id} className="card" style={{ marginBottom: 10 }}>
            <div className="row" style={{ justifyContent: "space-between", alignItems: "flex-start", gap: 8 }}>
              <div>
                <div className="name" style={{ fontWeight: 600 }}>{pb.name}</div>
                <div className="meta">
                  <span className="chip">{eventLabel(pb.trigger_event)}</span>{" "}
                  {pb.roles.map((r) => <span key={r} className="chip" style={{ marginLeft: 4 }}>{roleLabel(r)}</span>)}
                </div>
                {pb.description && <div className="meta" style={{ fontStyle: "italic", marginTop: 4 }}>{pb.description}</div>}
                <div className="meta" style={{ marginTop: 4 }}>{pb.steps_count} steps · {pb.runs_count} run(s)</div>
              </div>
              <div className="row" style={{ gap: 8 }}>
                <button className="btn-sm" onClick={() => api.playbook(pb.id).then(setDetail)}>Open</button>
                {canEdit && <button className="btn-sm purple" onClick={() => simulate(pb)}>Simulate</button>}
              </div>
            </div>
          </div>
        ))}
      </div>

      {detail && (
        <div className="card" style={{ marginTop: 18 }}>
          <div className="row" style={{ justifyContent: "space-between", alignItems: "center" }}>
            <strong>{detail.name} — latest runs</strong>
            <button className="btn-sm" onClick={() => setDetail(null)}>Close</button>
          </div>
          {runs.length === 0 && <p className="muted" style={{ marginTop: 8 }}>No runs yet — click “Simulate”, or book an appointment to fire it.</p>}
          {runs.slice(0, 3).map((run) => (
            <div key={run.id} style={{ marginTop: 12 }}>
              <div className="muted" style={{ fontSize: 12 }}>
                {eventLabel(run.trigger_event)} · anchor {run.anchor_at ?? "—"} · parties: {Object.keys(run.parties).map(roleLabel).join(", ")}
              </div>
              <table className="grid" style={{ marginTop: 6 }}>
                <thead><tr><th>Send at</th><th>Party</th><th>Anchored</th><th>Message</th><th>Content</th></tr></thead>
                <tbody>
                  {run.timeline.map((t, i) => (
                    <tr key={i}>
                      <td className="muted">{t.send_at}</td>
                      <td><span className="chip">{roleLabel(t.role)}</span> {t.party_label}</td>
                      <td>{t.anchored ? `${t.offset_hours}h vs anchor` : `${t.offset_hours}h after`}</td>
                      <td>{t.text ?? t.template_name}</td>
                      <td>
                        {t.media ? (
                          <a href={t.media.url ?? "#"} target="_blank" rel="noreferrer">
                            {t.media.type === "reel" ? "🎬" : t.media.type === "brochure" ? "📄" : "📎"} {t.media.title}
                          </a>
                        ) : "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
