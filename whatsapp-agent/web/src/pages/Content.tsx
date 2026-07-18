import { useEffect, useState } from "react";
import { api } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import type { ContentAsset } from "../api/types";

const KIND_BADGE: Record<string, string> = {
  reel: "🎬 reel", brochure: "📄 brochure", image: "🖼 image", video: "🎬 video", link: "🔗 link",
};

export function Content() {
  const { operator } = useAuth();
  const canEdit = operator?.role === "owner" || operator?.role === "admin";
  const [items, setItems] = useState<ContentAsset[]>([]);
  const [flash, setFlash] = useState("");

  // add form
  const [kind, setKind] = useState("link");
  const [title, setTitle] = useState("");
  const [url, setUrl] = useState("");
  const [caption, setCaption] = useState("");
  const [tags, setTags] = useState("");

  const load = () => { api.content().then(setItems).catch(() => {}); };
  useEffect(load, []);

  const add = async () => {
    if (!title.trim() || !url.trim()) return;
    await api.createContent({
      kind, title: title.trim(), url: url.trim(), caption: caption.trim() || null,
      tags: tags.split(",").map((t) => t.trim()).filter(Boolean),
    });
    setTitle(""); setUrl(""); setCaption(""); setTags("");
    load();
  };

  const importIg = async () => {
    setFlash("Importing from Instagram…");
    try {
      const r = await api.importInstagram();
      setFlash(`Imported ${r.imported} reel(s), skipped ${r.skipped} (already in library). Source: ${r.provider}.`);
      load();
    } catch {
      setFlash("Import failed (admin only, or Instagram not connected).");
    }
  };

  const remove = async (id: string) => {
    await api.deleteContent(id).catch(() => {});
    load();
  };

  return (
    <div>
      <h1 className="page-title">Content library</h1>
      <p className="page-sub">
        Reusable follow-up media — Instagram reels, brochures, images, links — that playbooks and
        sequences attach to their steps. Import the hospital's reels or add your own.
      </p>

      {canEdit && (
        <div className="card" style={{ marginBottom: 18 }}>
          <div className="row" style={{ justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
            <strong>Add content</strong>
            <button className="btn-sm purple" onClick={importIg}>Import from Instagram</button>
          </div>
          <div className="form-grid" style={{ marginTop: 10 }}>
            <select value={kind} onChange={(e) => setKind(e.target.value)}>
              <option value="reel">Reel</option>
              <option value="brochure">Brochure / PDF</option>
              <option value="image">Image / poster</option>
              <option value="video">Video</option>
              <option value="link">Link</option>
            </select>
            <input placeholder="Title" value={title} onChange={(e) => setTitle(e.target.value)} />
            <input placeholder="URL (reel link / PDF / image)" value={url} onChange={(e) => setUrl(e.target.value)} />
          </div>
          <div className="form-grid" style={{ marginTop: 8 }}>
            <input placeholder="Caption (optional)" value={caption} onChange={(e) => setCaption(e.target.value)} />
            <input placeholder="Tags, comma-separated (e.g. knee_replacement)" value={tags} onChange={(e) => setTags(e.target.value)} />
            <button className="btn-sm purple" disabled={!title.trim() || !url.trim()} onClick={add}>Add to library</button>
          </div>
          {flash && <p className="muted" style={{ marginTop: 8 }}>{flash}</p>}
        </div>
      )}

      <table className="grid">
        <thead>
          <tr><th>Type</th><th>Title</th><th>Tags</th><th>Source</th><th>Link</th>{canEdit && <th></th>}</tr>
        </thead>
        <tbody>
          {items.map((a) => (
            <tr key={a.id}>
              <td>{KIND_BADGE[a.kind] ?? a.kind}</td>
              <td>{a.title}{a.caption && <div className="muted" style={{ fontSize: 12 }}>{a.caption}</div>}</td>
              <td>{a.tags.map((t) => <span key={t} className="chip" style={{ marginRight: 4 }}>{t}</span>)}</td>
              <td><span className="st grey">{a.source}</span></td>
              <td><a href={a.url} target="_blank" rel="noreferrer">open</a></td>
              {canEdit && <td><button className="btn-sm danger" onClick={() => remove(a.id)}>×</button></td>}
            </tr>
          ))}
          {items.length === 0 && (
            <tr><td colSpan={canEdit ? 6 : 5} className="muted">No content yet — import from Instagram or add above.</td></tr>
          )}
        </tbody>
      </table>
    </div>
  );
}
