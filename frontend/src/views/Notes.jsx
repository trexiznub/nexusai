import { useCallback, useEffect, useRef, useState } from "react";
import { ChevronLeft, Pin, Plus, Search, Sparkles, Trash2 } from "lucide-react";
import { api, relativeTime, WORKSPACES } from "../lib/api";
import { useDebounced } from "../lib/hooks";
import { Empty, useFeedback } from "../components/ui";

export default function Notes({ intent, clearIntent, onAsk }) {
  const { toast, confirm } = useFeedback();
  const [notes, setNotes] = useState([]);
  const [query, setQuery] = useState("");
  const [workspace, setWorkspace] = useState("");
  const [active, setActive] = useState(null);
  const [draft, setDraft] = useState({ title: "", content: "" });
  const [saved, setSaved] = useState("");
  const debounced = useDebounced(query, 200);
  const saveTimer = useRef(null);
  const draftRef = useRef({ title: "", content: "" });

  const load = useCallback(async () => {
    const params = new URLSearchParams();
    if (debounced) params.set("q", debounced);
    if (workspace) params.set("workspace", workspace);
    const data = await api.get(`/api/notes?${params}`);
    setNotes(data.notes);
    return data.notes;
  }, [debounced, workspace]);

  useEffect(() => { load().catch(() => {}); }, [load]);

  const open = note => {
    clearTimeout(saveTimer.current);
    draftRef.current = { title: note.title, content: note.content };
    setActive(note); setDraft(draftRef.current); setSaved("");
  };

  const create = useCallback(async (ws) => {
    const { note } = await api.post("/api/notes", { title: "Untitled note", content: "", workspace: ws || workspace || "personal" });
    await load();
    open(note);
  }, [load, workspace]);

  useEffect(() => {
    if (!intent) return;
    if (intent === "new") create();
    else if (String(intent).startsWith("ws:")) setWorkspace(intent.slice(3));
    else api.get("/api/notes").then(d => { const n = d.notes.find(x => x.id === Number(intent)); if (n) open(n); });
    clearIntent();
  }, [intent]); // eslint-disable-line react-hooks/exhaustive-deps

  // Autosave 600 ms after typing stops.
  const update = changes => {
    draftRef.current = { ...draftRef.current, ...changes };
    setDraft(draftRef.current);
    setSaved("Editing…");
    clearTimeout(saveTimer.current);
    saveTimer.current = setTimeout(async () => {
      try {
        const { note } = await api.put(`/api/notes/${active.id}`, draftRef.current);
        setNotes(list => list.map(n => (n.id === note.id ? note : n)));
        setSaved("Saved on this Mac");
      } catch (error) { setSaved(error.message); }
    }, 600);
  };
  useEffect(() => () => clearTimeout(saveTimer.current), []);

  const togglePin = async () => {
    const { note } = await api.put(`/api/notes/${active.id}`, { pinned: !active.pinned });
    setActive(note); load();
  };
  const moveTo = async ws => {
    const { note } = await api.put(`/api/notes/${active.id}`, { workspace: ws });
    setActive(note); load();
  };
  const remove = async () => {
    if (!(await confirm({ title: "Delete this note?", message: `“${active.title || "Untitled note"}” will be permanently removed from this Mac.` }))) return;
    await api.del(`/api/notes/${active.id}`);
    setActive(null); load(); toast("Note deleted");
  };

  return (
    <div className={`notes ${active ? "editing" : ""}`}>
      <div className="notes-list">
        <div className="tools">
          <div className="search-field"><Search /><input className="input" value={query} onChange={e => setQuery(e.target.value)} placeholder="Search notes" aria-label="Search notes" /></div>
          <button className="icon-btn" onClick={() => create()} aria-label="New note" title="New note"><Plus /></button>
        </div>
        <div style={{ padding: "0 14px 10px" }}>
          <select className="select" value={workspace} onChange={e => setWorkspace(e.target.value)} aria-label="Workspace">
            <option value="">All workspaces</option>
            {WORKSPACES.map(w => <option key={w.id} value={w.id}>{w.label}</option>)}
          </select>
        </div>
        <div className="scroll">
          {notes.length === 0 && <p className="ctx-empty" style={{ padding: "12px" }}>{query ? "No notes match that search." : "No notes here yet."}</p>}
          {notes.map(n => (
            <button key={n.id} className={`note-row ${active?.id === n.id ? "active" : ""}`} onClick={() => open(n)}>
              <strong>{n.pinned && <Pin size={12} style={{ marginRight: 5, verticalAlign: -1, color: "var(--accent)" }} />}{n.title || "Untitled note"}</strong>
              <p>{n.content?.slice(0, 140) || "Empty note"}</p>
              <p style={{ fontSize: "var(--text-xs)", marginTop: 2 }}><span style={{ textTransform: "capitalize" }}>{n.workspace}</span> · {relativeTime(n.updated_at)}</p>
            </button>
          ))}
        </div>
      </div>

      <div className="note-editor">
        {!active ? (
          <Empty title="Capture an idea" action={<button className="btn btn-primary" onClick={() => create()}><Plus /> New note</button>}>
            Notes are stored on this Mac and become part of what Nexus can recall when you ask about them.
          </Empty>
        ) : (
          <>
            <div className="bar">
              <button className="icon-btn menu-btn" onClick={() => setActive(null)} aria-label="Back to notes"><ChevronLeft /></button>
              <span className="saved">{saved || `Edited ${relativeTime(active.updated_at)}`}</span>
              <select className="mode-select" value={active.workspace} onChange={e => moveTo(e.target.value)} aria-label="Move to workspace">
                {WORKSPACES.map(w => <option key={w.id} value={w.id}>{w.label}</option>)}
              </select>
              <button className="btn btn-ghost btn-sm" onClick={() => onAsk(`Summarise my note “${draft.title}” and suggest next steps:\n\n${draft.content}`)}>
                <Sparkles /> Summarise
              </button>
              <button className={`icon-btn ${active.pinned ? "on" : ""}`} onClick={togglePin} aria-label={active.pinned ? "Unpin" : "Pin"}><Pin /></button>
              <button className="icon-btn" onClick={remove} aria-label="Delete note"><Trash2 /></button>
            </div>
            <div className="paper">
              <div className="paper-inner">
                <input className="note-title" value={draft.title} onChange={e => update({ title: e.target.value })} placeholder="Title" aria-label="Note title" />
                <textarea className="note-body" value={draft.content} onChange={e => update({ content: e.target.value })} placeholder="Start writing…" aria-label="Note" autoFocus={!draft.content} />
              </div>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
