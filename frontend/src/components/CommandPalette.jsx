import { useEffect, useMemo, useRef, useState } from "react";
import {
  BookOpen, CheckSquare, Database, File, FileText, Folder, Maximize2, MessageSquare, Mic, Moon, Plus,
  Settings, Sparkles, StickyNote, Upload, Zap,
} from "lucide-react";
import { api, relativeTime, WORKSPACES } from "../lib/api";
import { useDebounced } from "../lib/hooks";
import { Orb } from "./ui";

const FILE_INTENT = /^(find|search for|locate|open|show)\s+(my\s+)?(.*)$/i;
const EXT_WORDS = { pdf: "pdf", pdfs: "pdf", doc: "docx", docs: "docx", word: "docx", excel: "xlsx", spreadsheet: "xlsx", sheet: "xlsx", csv: "csv", markdown: "md", slides: "pptx", deck: "pptx", powerpoint: "pptx" };

function parseFileIntent(text) {
  const match = text.match(FILE_INTENT);
  if (!match) return null;
  const words = match[3].toLowerCase().replace(/[^\w\s.-]/g, "").split(/\s+/).filter(Boolean);
  const exts = new Set();
  let recent = false;
  const terms = [];
  for (const w of words) {
    if (EXT_WORDS[w]) exts.add(EXT_WORDS[w]);
    else if (["latest", "recent", "newest", "last"].includes(w)) recent = true;
    else if (!["file", "files", "the", "a", "my", "document", "documents", "about", "on", "for"].includes(w)) terms.push(w);
  }
  if (!exts.size && !terms.length && !recent) return null;
  return { q: terms.join(" "), ext: [...exts].join(","), sort: recent || !terms.length ? "recent" : "relevance" };
}

export default function CommandPalette({ open, onClose, actions }) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState(null);
  const [files, setFiles] = useState(null);
  const [selected, setSelected] = useState(0);
  const inputRef = useRef(null);
  const listRef = useRef(null);
  const debounced = useDebounced(query, 160);

  useEffect(() => {
    if (open) { setQuery(""); setResults(null); setFiles(null); setSelected(0); setTimeout(() => inputRef.current?.focus(), 10); }
  }, [open]);

  useEffect(() => {
    if (!open || !debounced.trim()) { setResults(null); setFiles(null); return; }
    let cancelled = false;
    api.get(`/api/search?q=${encodeURIComponent(debounced)}&limit=4`).then(r => !cancelled && setResults(r)).catch(() => {});
    const intent = parseFileIntent(debounced);
    if (intent) {
      const params = new URLSearchParams({ q: intent.q, ext: intent.ext, sort: intent.sort, limit: "6" });
      api.get(`/api/files/search?${params}`).then(r => !cancelled && setFiles(r)).catch(() => setFiles(null));
    } else setFiles(null);
    return () => { cancelled = true; };
  }, [debounced, open]);

  const items = useMemo(() => {
    const q = query.trim();
    const lower = q.toLowerCase();
    const groups = [];

    if (q) {
      groups.push({ group: "Nexus", items: [
        { icon: Sparkles, label: `Ask Nexus: “${q}”`, hint: "↵", run: () => actions.ask(q) },
        { icon: Zap, label: `Quick capture: “${q}”`, hint: lower.startsWith("todo") || lower.startsWith("remind") ? "as task" : "as note", run: () => actions.capture(q) },
      ] });
    }

    if (files?.files?.length) {
      groups.push({ group: "Files in your granted folders", items: files.files.map(f => ({
        icon: f.extension === "pdf" || f.extension === "docx" ? FileText : File,
        label: f.name, hint: relativeTime(f.modified), run: () => actions.openFile(f),
      })) });
    } else if (files && !files.granted) {
      groups.push({ group: "Files", items: [{ icon: Folder, label: "Choose folders Nexus may search", hint: "Settings", run: () => actions.navigate("settings", "data") }] });
    }

    if (results) {
      const map = [
        ["conversations", "Conversations", MessageSquare, r => ({ label: r.title, hint: relativeTime(r.updated_at), run: () => actions.openConversation(r.id) })],
        ["notes", "Notes", StickyNote, r => ({ label: r.title || "Untitled", hint: r.workspace, run: () => actions.openNote(r.id) })],
        ["tasks", "Tasks", CheckSquare, r => ({ label: r.title, hint: r.status === "completed" ? "Done" : r.due_date || "", run: () => actions.navigate("tasks") })],
        ["documents", "Documents", BookOpen, r => ({ label: r.filename, hint: r.file_type, run: () => actions.navigate("documents") })],
        ["memories", "Memories", Database, r => ({ label: r.content, hint: r.category, run: () => actions.navigate("memory") })],
      ];
      for (const [key, group, icon, toItem] of map) {
        if (results[key]?.length) groups.push({ group, items: results[key].map(r => ({ icon, ...toItem(r) })) });
      }
    }

    const commands = [
      { icon: Mic, label: "Talk to Nexus (voice mode)", hint: "⌘J", run: () => actions.voice() },
      { icon: Plus, label: "New chat", hint: "⌘N", run: () => actions.newChat() },
      { icon: StickyNote, label: "Create a note", run: () => actions.newNote() },
      { icon: CheckSquare, label: "Show today's tasks", run: () => actions.navigate("tasks") },
      { icon: Plus, label: "Add a task", run: () => actions.newTask() },
      { icon: Upload, label: "Add documents to your knowledge base", run: () => actions.navigate("documents", "upload") },
      { icon: FileText, label: "Find my latest PDF", run: () => setQuery("find latest pdf") },
      { icon: Database, label: "Review what Nexus remembers", run: () => actions.navigate("memory") },
      { icon: Maximize2, label: "Toggle focus mode", hint: "⌘.", run: () => actions.toggleFocus() },
      { icon: Moon, label: "Switch light / dark appearance", run: () => actions.toggleTheme() },
      { icon: Settings, label: "Settings", hint: "⌘,", run: () => actions.navigate("settings") },
      ...WORKSPACES.map(w => ({ icon: Folder, label: `Open ${w.label} workspace`, run: () => actions.openWorkspace(w.id) })),
    ];
    const matching = q ? commands.filter(c => c.label.toLowerCase().includes(lower)) : commands.slice(0, 10);
    if (matching.length) groups.push({ group: q ? "Commands" : "Suggested", items: matching });
    return groups;
  }, [query, results, files, actions]);

  const flat = items.flatMap(g => g.items);
  useEffect(() => setSelected(0), [query]);
  useEffect(() => {
    listRef.current?.querySelector(".palette-item.selected")?.scrollIntoView({ block: "nearest" });
  }, [selected]);

  if (!open) return null;

  const run = item => { onClose(); item?.run(); };
  const onKey = e => {
    if (e.key === "ArrowDown") { e.preventDefault(); setSelected(s => Math.min(flat.length - 1, s + 1)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setSelected(s => Math.max(0, s - 1)); }
    else if (e.key === "Enter") { e.preventDefault(); run(flat[selected]); }
    else if (e.key === "Escape") onClose();
  };

  let index = -1;
  return (
    <>
      <div className="scrim" onClick={onClose} style={{ zIndex: 60 }} />
      <div className="palette" role="dialog" aria-modal="true" aria-label="Command palette">
        <div className="palette-input">
          <Orb size={18} />
          <input ref={inputRef} autoFocus value={query} onChange={e => setQuery(e.target.value)} onKeyDown={onKey}
            placeholder="Ask, search, or try “find my latest PDF”" aria-label="Command" />
        </div>
        <div className="palette-results" ref={listRef} role="listbox">
          {items.map(g => (
            <div key={g.group}>
              <div className="palette-group">{g.group}</div>
              {g.items.map(item => {
                index += 1;
                const i = index;
                const Icon = item.icon;
                return (
                  <button key={`${g.group}-${i}`} role="option" aria-selected={i === selected}
                    className={`palette-item ${i === selected ? "selected" : ""}`}
                    onMouseMove={() => setSelected(i)} onClick={() => run(item)}>
                    <Icon /><span className="grow">{item.label}</span>
                    {item.hint && <span className="hint">{item.hint}</span>}
                  </button>
                );
              })}
            </div>
          ))}
        </div>
        <div className="palette-foot"><span>↑↓ to move</span><span>↵ to run</span><span>esc to close</span></div>
      </div>
    </>
  );
}
