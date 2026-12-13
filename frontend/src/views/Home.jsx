import { useEffect, useState } from "react";
import { ArrowUpRight, FileText, Folder, MessageSquare, Mic, Plus, RefreshCw, StickyNote, Upload } from "lucide-react";
import { api, formatBytes, formatDue, relativeTime, WORKSPACES } from "../lib/api";
import { nextQuote } from "../lib/quotes";
import Ember from "../components/Ember";
import { Orb, useFeedback } from "../components/ui";

function partOfDay(date) {
  const h = date.getHours();
  if (h < 5) return "Late night";
  if (h < 12) return "Morning";
  if (h < 17) return "Afternoon";
  return "Evening";
}

function useClock() {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => { const t = setInterval(() => setNow(new Date()), 30_000); return () => clearInterval(t); }, []);
  return now;
}

const AI_TEXT = { active: "Local AI active", ready: "Local AI ready", loading: "Model loading", model_missing: "Model not installed", unavailable: "Ollama not running" };

export default function Home({ go, onAsk, onVoice, status, refreshCounts }) {
  const now = useClock();
  const { toast } = useFeedback();
  const [data, setData] = useState(null);
  const [system, setSystem] = useState(null);
  const [draft, setDraft] = useState("");
  const [quote, setQuote] = useState(() => nextQuote());

  const load = () => api.get("/api/dashboard").then(setData).catch(() => setData(d => d || { error: true }));
  useEffect(() => { load(); api.get("/api/system").then(setSystem).catch(() => {}); }, []);

  const complete = async task => {
    await api.put(`/api/tasks/${task.id}`, { status: "completed" });
    toast(`Completed “${task.title}”`);
    load(); refreshCounts?.();
  };

  const name = data?.name?.split(" ")[0];
  const c = data?.counts || {};
  const stats = [
    { value: c.open_tasks ?? 0, label: "Open tasks", sub: c.overdue ? `${c.overdue} overdue` : "On track", hot: c.overdue > 0, to: "tasks" },
    { value: c.done_today ?? 0, label: "Done today", sub: "Keep the streak", to: "tasks" },
    { value: c.notes ?? 0, label: "Notes", sub: "In your workspaces", to: "notes" },
    { value: c.documents ?? 0, label: "Documents", sub: `${c.memories ?? 0} memories`, to: "documents" },
  ];
  const ai = status ? AI_TEXT[status.ai_state] || AI_TEXT.unavailable : "Connecting";
  const memPct = system?.memory?.percent_used;
  const battery = system?.battery;

  return (
    <div className="page home"><div className="page-inner wide stagger">
      <section className="hero" style={{ "--i": 0 }}>
        <div className="hero-copy">
          <div className="hero-tags">
            <span className="tag"><i className={`live ${status?.ai_state === "active" || status?.ai_state === "ready" ? "" : "off"}`} />{ai}</span>
            <span className="tag">{partOfDay(now)} · {now.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" })} · {now.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })}</span>
          </div>
          <h2 className="hero-title">
            Welcome back{name ? "," : ""}<br />
            <span className="ember-text">{name ? `${name}.` : "to Nexus."}</span>
          </h2>
          <p className="hero-sub">Your private AI for study, work and everyday life — running entirely on this Mac.</p>

          <form className="ask" onSubmit={e => { e.preventDefault(); if (draft.trim()) onAsk(draft.trim()); }}>
            <Orb size={20} />
            <input value={draft} onChange={e => setDraft(e.target.value)} placeholder="Ask Nexus anything…" aria-label="Ask Nexus" />
            <button type="button" className="icon-btn" onClick={onVoice} aria-label="Speak to Nexus" title="Speak"><Mic /></button>
            <button className="btn btn-primary" disabled={!draft.trim()}>Ask</button>
          </form>
          <div className="hero-actions">
            <button className="btn btn-primary" onClick={() => onAsk("Plan my day based on my open tasks and priorities.")}>Plan my day</button>
            <button className="btn btn-secondary" onClick={onVoice}><Mic /> Talk to Nexus</button>
          </div>
        </div>

        <div className="hero-art">
          <Ember />
          <figure className="quote-card" key={quote.text}>
            <blockquote>“{quote.text}”</blockquote>
            <figcaption>
              <span>{quote.by}</span>
              <button className="icon-btn" onClick={() => setQuote(nextQuote())} aria-label="Another quote" title="Another quote"><RefreshCw /></button>
            </figcaption>
          </figure>
        </div>
      </section>

      <section className="stat-row" style={{ "--i": 1 }}>
        {stats.map(s => (
          <button key={s.label} className="stat-card" onClick={() => go(s.to)}>
            <span className="stat-label">{s.label}<ArrowUpRight /></span>
            <strong>{s.value}</strong>
            <span className={`stat-sub ${s.hot ? "hot" : ""}`}>{s.sub}</span>
          </button>
        ))}
      </section>

      <div className="home-grid">
        <section className="panel panel-pad" style={{ "--i": 2 }}>
          <div className="panel-title">Today's priorities <button className="link" onClick={() => go("tasks")}>All tasks</button></div>
          {!data?.priorities?.length ? (
            <p className="muted">Nothing due. Add a task from ⌘K with “todo …”.</p>
          ) : data.priorities.map(task => (
            <div className="priority" key={task.id}>
              <button className={`check pri-${task.priority}`} onClick={() => complete(task)} aria-label={`Complete ${task.title}`} />
              <div className="grow">
                <strong>{task.title}</strong>
                <span className={task.is_overdue ? "late" : ""}>{formatDue(task.due_date)}{task.priority === "urgent" || task.priority === "high" ? ` · ${task.priority}` : ""}</span>
              </div>
            </div>
          ))}
        </section>

        <section className="panel panel-pad" style={{ "--i": 3 }}>
          <div className="panel-title">Quick actions</div>
          <div className="quick-actions">
            <button className="quick-action" onClick={() => go("chat", "new")}><MessageSquare /> New chat</button>
            <button className="quick-action" onClick={() => go("notes", "new")}><StickyNote /> New note</button>
            <button className="quick-action" onClick={() => go("tasks", "new")}><Plus /> Add task</button>
            <button className="quick-action" onClick={() => go("documents", "upload")}><Upload /> Add document</button>
            <button className="quick-action" onClick={onVoice}><Mic /> Voice chat</button>
            <button className="quick-action" onClick={() => onAsk("Summarise my latest research notes.")}><FileText /> Summarise notes</button>
          </div>
        </section>

        <section className="panel panel-pad" style={{ "--i": 4 }}>
          <div className="panel-title">Continue where you left off <button className="link" onClick={() => go("chat")}>Chat</button></div>
          {!data?.recent_conversations?.length && !data?.recent_notes?.length ? (
            <p className="muted">Your recent conversations and notes will appear here.</p>
          ) : (
            <div className="list">
              {data.recent_conversations.slice(0, 3).map(r => (
                <button className="row" key={r.id} onClick={() => go("chat", r.id)}>
                  <MessageSquare size={15} color="var(--text-3)" />
                  <span className="grow title">{r.title}</span>
                  <span className="meta">{relativeTime(r.updated_at)}</span>
                </button>
              ))}
              {data.recent_notes.slice(0, 2).map(n => (
                <button className="row" key={`n${n.id}`} onClick={() => go("notes", n.id)}>
                  <StickyNote size={15} color="var(--text-3)" />
                  <span className="grow title">{n.title || "Untitled note"}</span>
                  <span className="meta">{relativeTime(n.updated_at)}</span>
                </button>
              ))}
            </div>
          )}
        </section>

        <section className="panel panel-pad" style={{ "--i": 5 }}>
          <div className="panel-title">This Mac <button className="link" onClick={() => go("settings", "system")}>Details</button></div>
          <div className="vitals">
            <div className="vital"><label>Local model</label><strong>{status?.active_model?.replace(":latest", "") || "—"}</strong>
              <small>{status?.last_tokens_per_second ? `${status.last_tokens_per_second} tok/s` : ""}</small></div>
            <div className="vital"><label>Battery</label><strong>{battery?.present ? `${battery.percent}%` : "—"}</strong><small>{battery?.present ? battery.state : ""}</small></div>
            <div className="vital"><label>Memory in use</label><strong>{memPct != null ? `${Math.round(memPct)}%` : "—"}</strong>
              <div className="meter"><i className={memPct > 85 ? "hot" : ""} style={{ width: `${memPct || 0}%` }} /></div></div>
            <div className="vital"><label>Disk free</label><strong>{system?.disk?.free != null ? formatBytes(system.disk.free) : "—"}</strong>
              <div className="meter"><i className={system?.disk?.percent_used > 90 ? "hot" : ""} style={{ width: `${system?.disk?.percent_used || 0}%` }} /></div></div>
          </div>
          {system?.suggestions?.[0] && <p className="muted" style={{ marginTop: 14 }}>{system.suggestions[0]}</p>}
        </section>

        <section className="panel panel-pad span-2" style={{ "--i": 6 }}>
          <div className="panel-title">Workspaces</div>
          <div className="workspace-strip">
            {WORKSPACES.map(w => (
              <button key={w.id} className="workspace-pill" onClick={() => go("notes", `ws:${w.id}`)}>
                <Folder size={14} /> {w.label} <i>{data?.workspaces?.[w.id] || 0}</i>
              </button>
            ))}
          </div>
        </section>
      </div>
    </div></div>
  );
}
