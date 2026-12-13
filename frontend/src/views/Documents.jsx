import { useCallback, useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import { mdPlugins } from "../lib/markdown";
import { Check, File, FileSpreadsheet, FileText, MessageSquare, RefreshCw, Search, Sparkles, Trash2, Upload, X } from "lucide-react";
import { api, formatBytes, relativeTime, stream } from "../lib/api";
import { Empty, Notice, Orb, useFeedback } from "../components/ui";
import ResearchPanel from "../components/ResearchPanel";

const ACCEPT = ".pdf,.docx,.xlsx,.csv,.txt,.md";
const iconFor = type => (type === "xlsx" || type === "csv" ? FileSpreadsheet : type === "pdf" || type === "docx" ? FileText : File);

export default function Documents({ intent, clearIntent, onAsk }) {
  const { toast, confirm } = useFeedback();
  const [docs, setDocs] = useState([]);
  const [query, setQuery] = useState("");
  const [drag, setDrag] = useState(false);
  const [progress, setProgress] = useState(null);
  const [error, setError] = useState("");
  const [summary, setSummary] = useState(null);
  const [selected, setSelected] = useState([]);
  const toggle = id => setSelected(sel => (sel.includes(id) ? sel.filter(x => x !== id) : [...sel, id]));
  const fileRef = useRef(null);
  const abortRef = useRef(null);

  const load = useCallback(() => api.get("/api/documents").then(d => setDocs(d.documents)).catch(e => setError(e.message)), []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { if (intent === "upload") { setTimeout(() => fileRef.current?.click(), 150); clearIntent(); } }, [intent]); // eslint-disable-line

  const upload = async fileList => {
    const files = Array.from(fileList || []);
    if (!files.length) return;
    setError("");
    const failures = [];
    let done = 0;
    for (const [i, file] of files.entries()) {
      setProgress(`Indexing ${file.name} (${i + 1} of ${files.length})`);
      try {
        const form = new FormData();
        form.append("file", file);
        await api.upload("/api/documents/upload", form);
        done += 1;
      } catch (e) { failures.push(`${file.name}: ${e.message}`); }
    }
    setProgress(null);
    if (done) toast(`${done} document${done === 1 ? "" : "s"} added to your knowledge base`);
    if (failures.length) setError(failures.join(" · "));
    if (fileRef.current) fileRef.current.value = "";
    load();
  };

  const remove = async doc => {
    if (!(await confirm({ title: "Remove this document?", message: `“${doc.filename}” and its search index will be deleted from Nexus. The original file on your Mac is not touched.`, action: "Remove" }))) return;
    await api.del(`/api/documents/${doc.id}`);
    if (summary?.doc.id === doc.id) setSummary(null);
    setSelected(sel => sel.filter(x => x !== doc.id));
    toast("Document removed"); load();
  };

  const summarise = async (doc, style) => {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    setSummary({ doc, style, text: "", running: true });
    let text = "";
    try {
      await stream(`/api/documents/${doc.id}/summarize?style=${style}`, undefined, e => {
        if (e.reset) text = "";
        if (e.token) { text += e.token; setSummary(s => s && { ...s, text }); }
      }, controller.signal);
      setSummary(s => s && { ...s, running: false });
    } catch (e) {
      if (e.name !== "AbortError") setSummary(s => s && { ...s, running: false, error: e.message });
    }
  };

  const visible = docs.filter(d => d.filename.toLowerCase().includes(query.toLowerCase()));

  return (
    <div className="page"
      onDragOver={e => { e.preventDefault(); setDrag(true); }}
      onDragLeave={e => { if (!e.currentTarget.contains(e.relatedTarget)) setDrag(false); }}
      onDrop={e => { e.preventDefault(); setDrag(false); upload(e.dataTransfer.files); }}>
      <div className="page-inner view-enter">
        <div className="page-head">
          <div>
            <h2>Documents</h2>
            <p>Files you add here are read and indexed on this Mac so Nexus can quote and summarise them. Copies are kept in the Nexus folder.</p>
          </div>
          <div className="actions"><button className="btn btn-ghost" onClick={load} aria-label="Refresh"><RefreshCw /></button></div>
        </div>

        <div className={`dropzone ${drag ? "active" : ""}`}>
          <input ref={fileRef} type="file" accept={ACCEPT} multiple hidden onChange={e => upload(e.target.files)} />
          {progress ? (
            <><Orb size={28} state="thinking" className="" /><strong style={{ marginTop: 12 }}>{progress}</strong><p>Extracting text and creating local embeddings.</p></>
          ) : (
            <>
              <strong>Drop files anywhere on this page</strong>
              <p>PDF, Word, Excel, CSV, Markdown and text, up to 20 MB each.</p>
              <button className="btn btn-primary" onClick={() => fileRef.current?.click()}><Upload /> Choose files</button>
            </>
          )}
        </div>

        <Notice onClose={() => setError("")}>{error}</Notice>

        {summary && (
          <section className="panel panel-pad summary-sheet" style={{ marginBottom: 20 }}>
            <div className="panel-title">
              <Sparkles size={15} /> {summary.style === "revision" ? "Revision sheet" : summary.style === "detailed" ? "Detailed summary" : "Summary"} · {summary.doc.filename}
              <button className="link" onClick={() => { abortRef.current?.abort(); setSummary(null); }} aria-label="Close summary"><X size={15} /></button>
            </div>
            {summary.error ? <Notice>{summary.error}</Notice> : !summary.text ? (
              <div className="thinking-line"><Orb size={16} state="thinking" /> Reading the document…</div>
            ) : <div className={`md ${summary.running ? "caret" : ""}`}><ReactMarkdown remarkPlugins={mdPlugins}>{summary.text}</ReactMarkdown></div>}
          </section>
        )}

        {docs.length > 1 && <ResearchPanel selected={selected} total={docs.length} />}

        <div className="toolbar">
          <div className="search-field"><Search /><input className="input" placeholder="Filter by file name" value={query} onChange={e => setQuery(e.target.value)} aria-label="Filter documents" /></div>
          {docs.length > 1 && (
            <button className="btn btn-secondary btn-sm" onClick={() => setSelected(selected.length === visible.length ? [] : visible.map(d => d.id))}>
              {selected.length === visible.length && visible.length ? "Clear selection" : "Select all"}
            </button>
          )}
          <span style={{ color: "var(--text-3)", fontSize: "var(--text-sm)" }}>{selected.length ? `${selected.length} selected · ` : ""}{docs.length} indexed</span>
        </div>

        <div className="panel">
          {visible.length === 0 ? (
            <Empty title={docs.length ? "No file names match" : "Your knowledge base is empty"}>
              {docs.length ? "Try a different filter." : "Add lecture notes, case studies or your CV, then ask questions like “summarise my latest research notes”."}
            </Empty>
          ) : visible.map(doc => {
            const Icon = iconFor(doc.file_type);
            return (
              <div className={`row ${selected.includes(doc.id) ? "selected" : ""}`} key={doc.id}>
                <button className={`check square ${selected.includes(doc.id) ? "done" : ""}`} onClick={() => toggle(doc.id)}
                  aria-label={selected.includes(doc.id) ? `Deselect ${doc.filename}` : `Select ${doc.filename}`}>
                  {selected.includes(doc.id) && <Check />}
                </button>
                <span className="file-glyph"><Icon /></span>
                <div className="grow">
                  <div className="title" title={doc.filename}>{doc.filename}</div>
                  <div className="meta">{doc.file_type.toUpperCase()} · {formatBytes(doc.file_size)} · {doc.chunk_count} passages · added {relativeTime(doc.uploaded_at)}</div>
                </div>
                <div className="row-actions">
                  <button className="btn btn-ghost btn-sm" onClick={() => summarise(doc, "brief")}>Summarise</button>
                  <button className="btn btn-ghost btn-sm" onClick={() => summarise(doc, "revision")}>Revision sheet</button>
                  <button className="icon-btn" title="Ask about this document" aria-label="Ask about this document" onClick={() => onAsk(`Using my document “${doc.filename}”, `, { draft: true })}><MessageSquare /></button>
                  <button className="icon-btn" onClick={() => remove(doc)} aria-label="Remove document"><Trash2 /></button>
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
