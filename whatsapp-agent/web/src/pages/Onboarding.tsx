import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import { ApiError } from "../api/client";
import type { BusinessProfile, KnowledgeChunk, OnboardingSource } from "../api/types";

// Onboarding console (Phase 6): teach the agent about this org's business by
// upserting a profile and feeding the knowledge base — pasted text, crawled
// URLs, PDFs, and images. Every source's ingestion status is shown live.

const statusClass = (s: string): string => {
  if (s === "ingested") return "green";
  if (s === "failed") return "red";
  if (s === "processing" || s === "pending") return "yellow";
  return "grey";
};

// Read a File as base64 (FileReader yields a data: URL; the client strips the prefix).
function readBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(reader.error ?? new Error("read failed"));
    reader.readAsDataURL(file);
  });
}

export function Onboarding() {
  const [profile, setProfile] = useState<BusinessProfile>({});
  const [sources, setSources] = useState<OnboardingSource[]>([]);
  const [label, setLabel] = useState("business-details");
  const [text, setText] = useState("");
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [savedAt, setSavedAt] = useState<number | null>(null);
  const [testQ, setTestQ] = useState("");
  const [retrieval, setRetrieval] = useState<KnowledgeChunk[] | null>(null);
  const pdfInput = useRef<HTMLInputElement>(null);
  const imgInput = useRef<HTMLInputElement>(null);

  const runRetrieval = () => {
    if (!testQ.trim()) return;
    setBusy("retr");
    setError(null);
    api.knowledgeFetch(testQ.trim())
      .then((r) => setRetrieval(r.chunks))
      .catch((e) => setError(e instanceof ApiError ? e.message : "Retrieval failed"))
      .finally(() => setBusy(null));
  };

  const loadSources = useCallback(
    () => api.onboardingSources().then((r) => setSources(r.sources)).catch(() => {}),
    [],
  );
  useEffect(() => {
    api.onboardingProfile().then(setProfile).catch(() => {});
    loadSources();
  }, [loadSources]);

  // Run an ingestion call, surface errors, and refresh the source list afterwards.
  const ingest = async (tag: string, fn: () => Promise<unknown>) => {
    setBusy(tag);
    setError(null);
    try {
      await fn();
      await loadSources();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Ingestion failed");
    } finally {
      setBusy(null);
    }
  };

  const saveProfile = async () => {
    setBusy("profile");
    setError(null);
    try {
      const saved = await api.saveOnboardingProfile({
        name: profile.name ?? "",
        details: profile.details ?? "",
        policies: profile.policies ?? "",
      });
      setProfile(saved);
      setSavedAt(Date.now());
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Save failed");
    } finally {
      setBusy(null);
    }
  };

  const addText = () =>
    text.trim() &&
    ingest("text", () => api.ingestText(label.trim() || "business-details", text.trim())).then(() => setText(""));
  const addUrl = () => url.trim() && ingest("url", () => api.ingestUrl(url.trim())).then(() => setUrl(""));

  const onFile = (kind: "pdf" | "image") => async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const b64 = await readBase64(file);
    await ingest(kind, () =>
      kind === "pdf"
        ? api.ingestPdf(file.name, b64)
        : api.ingestImage(file.name, b64, file.type || "image/png"),
    );
    e.target.value = ""; // allow re-selecting the same file
  };

  return (
    <div>
      <h1 className="page-title">Onboarding</h1>
      <p className="page-sub">
        Teach the agent your business. Profile + knowledge feed the grounded RAG replies — try them in the Playground.
      </p>

      {error && <div className="error" style={{ marginBottom: 14 }}>{error}</div>}

      <div className="card" style={{ marginBottom: 18 }}>
        <strong>Business profile</strong>
        <div className="form-grid" style={{ marginTop: 10 }}>
          <input
            placeholder="Business name"
            value={profile.name ?? ""}
            onChange={(e) => setProfile({ ...profile, name: e.target.value })}
          />
          <button className="btn-sm purple" disabled={busy === "profile"} onClick={saveProfile}>
            {busy === "profile" ? "Saving…" : "Save profile"}
          </button>
        </div>
        <textarea
          style={{ marginTop: 10, width: "100%" }}
          rows={2}
          placeholder="What the business does (offerings, audience)…"
          value={profile.details ?? ""}
          onChange={(e) => setProfile({ ...profile, details: e.target.value })}
        />
        <textarea
          style={{ marginTop: 10, width: "100%" }}
          rows={2}
          placeholder="Policies (refunds, hours, disclaimers)…"
          value={profile.policies ?? ""}
          onChange={(e) => setProfile({ ...profile, policies: e.target.value })}
        />
        {savedAt && <div className="muted" style={{ marginTop: 8, fontSize: 13 }}>Profile saved.</div>}
      </div>

      <div className="card" style={{ marginBottom: 18 }}>
        <strong>Knowledge base</strong>
        <p className="muted" style={{ fontSize: 13, margin: "4px 0 12px" }}>
          Paste text, crawl a page, or upload a PDF / image. Each source is chunked into the org's KB.
        </p>

        <div className="form-grid">
          <input placeholder="Label" value={label} onChange={(e) => setLabel(e.target.value)} />
          <button className="btn-sm" disabled={busy === "text" || !text.trim()} onClick={addText}>
            {busy === "text" ? "Ingesting…" : "Add text"}
          </button>
        </div>
        <textarea
          style={{ marginTop: 10, width: "100%" }}
          rows={3}
          placeholder="Paste business details, FAQs, product info…"
          value={text}
          onChange={(e) => setText(e.target.value)}
        />

        <div className="form-grid" style={{ marginTop: 14 }}>
          <input
            placeholder="https://your-site.example/about"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && addUrl()}
          />
          <button className="btn-sm" disabled={busy === "url" || !url.trim()} onClick={addUrl}>
            {busy === "url" ? "Crawling…" : "Add URL"}
          </button>
        </div>

        <div className="row" style={{ marginTop: 14, gap: 10 }}>
          <button className="btn-sm" disabled={busy === "pdf"} onClick={() => pdfInput.current?.click()}>
            {busy === "pdf" ? "Uploading…" : "Upload PDF"}
          </button>
          <button className="btn-sm" disabled={busy === "image"} onClick={() => imgInput.current?.click()}>
            {busy === "image" ? "Uploading…" : "Upload image"}
          </button>
          <input ref={pdfInput} type="file" accept="application/pdf" hidden onChange={onFile("pdf")} />
          <input ref={imgInput} type="file" accept="image/*" hidden onChange={onFile("image")} />
        </div>
      </div>

      <div className="section-label">Sources ({sources.length})</div>
      {sources.length === 0 ? (
        <div className="muted" style={{ fontSize: 13, padding: "0 4px" }}>No sources yet.</div>
      ) : (
        <table className="grid">
          <thead>
            <tr>
              <th>Source</th>
              <th>Kind</th>
              <th>Status</th>
              <th>Chunks</th>
              <th>Detail</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {sources.map((s) => (
              <tr key={s.id}>
                <td>{s.label}</td>
                <td><span className="chip">{s.kind}</span></td>
                <td><span className={`st ${statusClass(s.status)}`}>{s.status}</span></td>
                <td>{s.chunks}</td>
                <td className="muted">{s.detail ?? ""}</td>
                <td>
                  <button className="btn-sm danger" disabled={busy === `del-${s.id}`}
                          onClick={() => ingest(`del-${s.id}`, () => api.deleteSource(s.id))}>
                    Remove
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      {/* Test retrieval — see exactly what the AI would pull for a query. */}
      <div className="card" style={{ marginTop: 18, maxWidth: 720 }}>
        <strong>Test retrieval</strong>
        <p className="muted" style={{ fontSize: 13, margin: "4px 0 8px" }}>
          Check what the AI retrieves from the KB for a query (the grounding behind its answers).
        </p>
        <div className="composer" style={{ border: "none", padding: 0 }}>
          <input style={{ flex: 1 }} value={testQ} onChange={(e) => setTestQ(e.target.value)}
                 onKeyDown={(e) => e.key === "Enter" && runRetrieval()} placeholder="e.g. what is the fee?" />
          <button className="btn-sm" disabled={busy === "retr" || !testQ.trim()} onClick={runRetrieval}>Search</button>
        </div>
        {retrieval && (
          <div style={{ marginTop: 10 }}>
            {retrieval.length === 0 && <div className="muted" style={{ fontSize: 13 }}>No matching chunks — add more knowledge.</div>}
            {retrieval.map((c, i) => (
              <div key={i} className="bubble ai" style={{ marginBottom: 6 }}>
                <div className="turn">score {(c.score * 100).toFixed(0)}% · {c.citation.source ?? "kb"}</div>
                <div>{c.content}</div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
