import { useCallback, useEffect, useState } from "react";
import { Pencil, Plus, Search, Trash2 } from "lucide-react";
import { api, relativeTime } from "../lib/api";
import { Dialog, Empty, Notice, useFeedback } from "../components/ui";

const CATEGORIES = ["General", "Personal", "Education", "Career", "Projects", "Business", "Finance", "Preferences", "Goals"];

export default function Memory() {
  const { toast, confirm } = useFeedback();
  const [memories, setMemories] = useState([]);
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState("");
  const [editing, setEditing] = useState(null);
  const [form, setForm] = useState({ content: "", category: "General" });
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  const load = useCallback(() => api.get("/api/memories").then(d => setMemories(d.memories)).catch(e => setError(e.message)), []);
  useEffect(() => { load(); }, [load]);

  const open = memory => { setEditing(memory || "new"); setForm(memory ? { content: memory.content, category: memory.category } : { content: "", category: "General" }); setError(""); };

  const save = async e => {
    e.preventDefault();
    setSaving(true);
    try {
      const res = editing === "new" ? await api.post("/api/memories", form) : await api.put(`/api/memories/${editing.id}`, form);
      setEditing(null);
      toast(res.indexed === false ? "Saved. It will become searchable when the embedding model is available." : editing === "new" ? "Nexus will remember this" : "Memory updated");
      load();
    } catch (err) { setError(err.message); } finally { setSaving(false); }
  };

  const remove = async memory => {
    if (!(await confirm({ title: "Forget this?", message: "Nexus will permanently delete this memory and stop using it in answers.", action: "Forget" }))) return;
    await api.del(`/api/memories/${memory.id}`);
    toast("Memory deleted"); load();
  };

  const q = query.toLowerCase();
  const visible = memories.filter(m => (!category || m.category === category) && (m.content.toLowerCase().includes(q) || m.category.toLowerCase().includes(q)));
  const used = [...new Set(memories.map(m => m.category))];

  return (
    <div className="page"><div className="page-inner narrow view-enter">
      <div className="page-head">
        <div>
          <h2>Memory</h2>
          <p>Facts you've chosen to let Nexus remember. It uses them only when they're relevant, and never saves anything on its own.</p>
        </div>
        <div className="actions"><button className="btn btn-primary" onClick={() => open(null)}><Plus /> Add memory</button></div>
      </div>
      <Notice onClose={() => setError("")}>{!editing && error}</Notice>
      <div className="toolbar">
        <div className="search-field"><Search /><input className="input" value={query} onChange={e => setQuery(e.target.value)} placeholder="Search memories" aria-label="Search memories" /></div>
        <select className="mode-select" value={category} onChange={e => setCategory(e.target.value)} aria-label="Category">
          <option value="">All categories</option>
          {used.map(c => <option key={c}>{c}</option>)}
        </select>
      </div>
      <div className="panel">
        {visible.length === 0 ? (
          <Empty title={memories.length ? "No memories match" : "Nothing remembered yet"}
            action={!memories.length && <button className="btn btn-primary" onClick={() => open(null)}><Plus /> Add your first memory</button>}>
            {memories.length ? "Try a different search." : "For example: “I'm pursuing an MBA in Sustainability Management” or “I prefer concise answers with examples.”"}
          </Empty>
        ) : visible.map(m => (
          <div className="row" key={m.id} style={{ alignItems: "flex-start" }}>
            <div className="grow">
              <div style={{ whiteSpace: "pre-wrap" }}>{m.content}</div>
              <div className="task-meta"><span className="chip violet">{m.category}</span><span className="chip">Saved {relativeTime(m.created_at)}</span>{!m.indexed && <span className="chip warn">Not yet searchable</span>}</div>
            </div>
            <div className="row-actions">
              <button className="icon-btn" onClick={() => open(m)} aria-label="Edit memory"><Pencil /></button>
              <button className="icon-btn" onClick={() => remove(m)} aria-label="Delete memory"><Trash2 /></button>
            </div>
          </div>
        ))}
      </div>

      <Dialog open={!!editing} onClose={() => !saving && setEditing(null)} labelledBy="mem-title">
        <form onSubmit={save}>
          <h3 id="mem-title">{editing === "new" ? "Remember something" : "Edit memory"}</h3>
          <p className="lead">Saved only when you choose Save. Stored in the local database on this Mac.</p>
          <Notice onClose={() => setError("")}>{error}</Notice>
          <div className="field"><label htmlFor="m-content">What should Nexus remember?</label>
            <textarea id="m-content" className="textarea" rows={4} value={form.content} onChange={e => setForm({ ...form, content: e.target.value })} required /></div>
          <div className="field"><label htmlFor="m-cat">Category</label>
            <select id="m-cat" className="select" value={form.category} onChange={e => setForm({ ...form, category: e.target.value })}>
              {CATEGORIES.map(c => <option key={c}>{c}</option>)}</select></div>
          <div className="actions">
            <button type="button" className="btn btn-secondary" onClick={() => setEditing(null)}>Cancel</button>
            <button className="btn btn-primary" disabled={saving || !form.content.trim()}>{saving ? "Saving…" : "Save"}</button>
          </div>
        </form>
      </Dialog>
    </div></div>
  );
}
