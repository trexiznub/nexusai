import { useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import { mdPlugins } from "../lib/markdown";
import { ArrowUp, BookOpen, Check, Copy, Square, StickyNote } from "lucide-react";
import { api, copyText, stream } from "../lib/api";
import { Notice, Orb, useFeedback } from "./ui";

const STYLES = [
  { id: "answer", label: "Ask" },
  { id: "summary", label: "Summarise" },
  { id: "compare", label: "Compare" },
  { id: "revision", label: "Revision sheet" },
];

/** Ask one question across many documents; shows live reading progress. */
export default function ResearchPanel({ selected, total }) {
  const { toast } = useFeedback();
  const [style, setStyle] = useState("answer");
  const [question, setQuestion] = useState("");
  const [run, setRun] = useState(null);
  const [copied, setCopied] = useState(false);
  const abortRef = useRef(null);
  const count = selected.length || total;
  const busy = run?.running;

  const start = async e => {
    e?.preventDefault();
    if (busy || !count || (style === "answer" && !question.trim())) return;
    const controller = new AbortController();
    abortRef.current = controller;
    const started = performance.now();
    let text = "";
    setRun({ running: true, done: 0, total: count, read: [], text: "", sources: [], phase: "reading" });
    try {
      await stream("/api/documents/analyze", { document_ids: selected, question, style }, e => {
        if (e.progress) {
          setRun(r => ({
            ...r, done: e.progress.done, total: e.progress.total, phase: e.progress.phase,
            read: e.progress.filename ? [...r.read, { name: e.progress.filename, relevant: e.progress.relevant }] : r.read,
          }));
        }
        if (e.sources) setRun(r => ({ ...r, sources: e.sources }));
        if (e.reset) text = "";
        if (e.token) { text += e.token; setRun(r => ({ ...r, text, phase: "writing" })); }
      }, controller.signal);
      setRun(r => ({ ...r, running: false, seconds: Math.round((performance.now() - started) / 1000) }));
    } catch (error) {
      setRun(r => ({ ...r, running: false, error: error.name === "AbortError" ? null : error.message }));
    }
  };

  const copy = async () => { await copyText(run.text); setCopied(true); setTimeout(() => setCopied(false), 1400); };
  const save = async () => {
    const title = style === "answer" ? question.slice(0, 80) : `${STYLES.find(s => s.id === style).label} of ${count} documents`;
    await api.post("/api/notes", { title, content: run.text, workspace: "knowledge" });
    toast("Saved to Notes");
  };

  const pct = run ? Math.round((run.done / Math.max(run.total, 1)) * 100) : 0;
  const relevant = run?.read.filter(r => r.relevant).length ?? 0;

  return (
    <section className="panel panel-pad research">
      <div className="research-head">
        <div>
          <h3>Ask across {selected.length ? `${count} selected` : `all ${total}`} document{count === 1 ? "" : "s"}</h3>
          <p>Nexus reads each document separately, takes notes with page references, then combines them into one answer.</p>
        </div>
        <div className="segmented" role="tablist">
          {STYLES.map(s => (
            <button key={s.id} className={style === s.id ? "on" : ""} onClick={() => setStyle(s.id)} role="tab" aria-selected={style === s.id}>{s.label}</button>
          ))}
        </div>
      </div>

      <form className="ask research-ask" onSubmit={start}>
        <Orb size={18} state={busy ? "thinking" : ""} />
        <input value={question} onChange={e => setQuestion(e.target.value)} disabled={busy}
          placeholder={style === "answer" ? "e.g. What do these readings say about green bonds in India?" : "Optional focus, e.g. “carbon pricing”"}
          aria-label="Question for your documents" />
        {busy ? (
          <button type="button" className="send-btn stop" onClick={() => abortRef.current?.abort()} aria-label="Stop"><Square size={12} fill="currentColor" /></button>
        ) : (
          <button className="send-btn" disabled={!count || (style === "answer" && !question.trim())} aria-label="Start"><ArrowUp /></button>
        )}
      </form>

      {run && (
        <div className="research-run">
          {run.phase === "reading" && (
            <div className="reading">
              <div className="reading-top">
                <span>Reading {run.done} of {run.total}</span>
                <span className="muted">{relevant} relevant so far</span>
              </div>
              <div className="meter big"><i style={{ width: `${pct}%` }} /></div>
              <div className="read-list">
                {run.read.slice(-6).map((r, i) => (
                  <span key={`${r.name}-${i}`} className={`chip ${r.relevant ? "accent" : ""}`}>{r.relevant ? <Check /> : null}{r.name}</span>
                ))}
              </div>
            </div>
          )}
          {run.phase === "writing" && !run.text && <div className="thinking-line"><Orb size={16} state="thinking" /> Combining notes from {run.sources.length} documents…</div>}
          <Notice onClose={() => setRun(r => ({ ...r, error: null }))}>{run.error}</Notice>
          {run.text && (
            <>
              <div className={`md ${run.running ? "caret" : ""}`}><ReactMarkdown remarkPlugins={mdPlugins}>{run.text}</ReactMarkdown></div>
              {!run.running && (
                <>
                  <div className="sources">
                    {run.sources.map(s => <span key={s.label} className="chip accent"><BookOpen />{s.label}: {s.filename}</span>)}
                  </div>
                  <div className="msg-tools" style={{ opacity: 1 }}>
                    <button className="icon-btn" onClick={copy} aria-label="Copy">{copied ? <Check /> : <Copy />}</button>
                    <button className="icon-btn" onClick={save} aria-label="Save as note"><StickyNote /></button>
                    {run.seconds != null && <span className="stat">Read {run.total} documents in {run.seconds}s</span>}
                  </div>
                </>
              )}
            </>
          )}
        </div>
      )}
    </section>
  );
}
