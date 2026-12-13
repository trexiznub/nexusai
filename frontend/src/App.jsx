import { lazy, Suspense, useCallback, useEffect, useMemo, useState } from "react";
import { Maximize2, Menu, Minimize2, Search, Sparkles, X } from "lucide-react";
import { flushSync } from "react-dom";
import { api } from "./lib/api";
import { usePref, useStatus } from "./lib/hooks";
import Sidebar, { NAV } from "./components/Sidebar";
import StatusPill from "./components/StatusPill";
import CommandPalette from "./components/CommandPalette";
import { FeedbackProvider, useFeedback } from "./components/ui";
import Ember from "./components/Ember";
import VoiceMode from "./components/VoiceMode";
import { nextQuote } from "./lib/quotes";
import Home from "./views/Home";
import Chat from "./views/Chat";

// Less-used views load on demand to keep startup fast.
const Notes = lazy(() => import("./views/Notes"));
const Tasks = lazy(() => import("./views/Tasks"));
const Documents = lazy(() => import("./views/Documents"));
const Memory = lazy(() => import("./views/Memory"));
const Media = lazy(() => import("./views/Media"));
const Settings = lazy(() => import("./views/Settings"));

const TITLES = { ...Object.fromEntries(NAV.map(n => [n.id, n.label])), settings: "Settings" };

function Shell() {
  const { toast } = useFeedback();
  const [view, setView] = usePref("view", "home");
  const [theme, setTheme] = usePref("theme", "dark");
  const [quotesOn, setQuotesOn] = usePref("quotes", true);
  const [focus, setFocus] = useState(false);
  const [navOpen, setNavOpen] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [conversationId, setConversationId] = useState(null);
  const [conversations, setConversations] = useState([]);
  const [profile, setProfile] = useState(null);
  const [counts, setCounts] = useState(null);
  const [pending, setPending] = useState(null);   // prompt handed to Chat
  const [intent, setIntent] = useState(null);     // e.g. "new", "upload", note id
  const [settingsSection, setSettingsSection] = useState(null);
  const [generating, setGenerating] = useState(false);
  const [quote, setQuote] = useState(null);

  // A quote now and then while Nexus is open (every 45 minutes of visible time).
  useEffect(() => {
    if (!quotesOn) return;
    let visibleMs = 0;
    const t = setInterval(() => {
      if (document.hidden) return;
      visibleMs += 60_000;
      if (visibleMs >= 45 * 60_000) { visibleMs = 0; setQuote(nextQuote()); }
    }, 60_000);
    return () => clearInterval(t);
  }, [quotesOn]);
  const { status, backendUp, refresh: refreshStatus } = useStatus();

  // The iPhone launcher opens straight onto the pairing screen.
  useEffect(() => {
    if (window.location.hash === "#voice") {
      setVoiceOpen(true);
      history.replaceState(null, "", window.location.pathname);
    }
    if (window.location.hash === "#pair-iphone") {
      setSettingsSection("iphone"); setView("settings");
      history.replaceState(null, "", window.location.pathname);
    }
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const media = window.matchMedia("(prefers-color-scheme: light)");
    const apply = () => document.documentElement.setAttribute("data-theme", theme === "system" ? (media.matches ? "light" : "dark") : theme);
    apply();
    media.addEventListener("change", apply);
    return () => media.removeEventListener("change", apply);
  }, [theme]);

  const loadConversations = useCallback(() => api.get("/api/conversations?limit=40").then(d => setConversations(d.conversations)).catch(() => {}), []);
  const loadCounts = useCallback(() => api.get("/api/dashboard").then(d => setCounts(d.counts)).catch(() => {}), []);
  const loadProfile = useCallback(() => api.get("/api/profile").then(d => setProfile(d.profile)).catch(() => {}), []);
  useEffect(() => { loadConversations(); loadCounts(); loadProfile(); }, [loadConversations, loadCounts, loadProfile, backendUp]);

  const navigate = useCallback((target, arg) => {
    const run = () => flushSync(() => go(target, arg));
    if (document.startViewTransition && !window.matchMedia("(prefers-reduced-motion: reduce)").matches) document.startViewTransition(run);
    else run();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const go = (target, arg) => {
    setNavOpen(false);
    if (target === "chat") {
      if (arg === "new") setConversationId(null);
      else if (arg) setConversationId(arg);
    } else if (target === "settings") setSettingsSection(arg || null);
    else if (arg) setIntent(arg);
    setView(target);
  };

  const ask = useCallback((text, opts = {}) => {
    if (!opts.draft) setConversationId(null);
    setPending({ text, draft: !!opts.draft });
    setView("chat"); setNavOpen(false);
  }, [setView]);

  const [voiceOpen, setVoiceOpen] = useState(false);
  const startVoice = useCallback(() => setVoiceOpen(true), []);

  const actions = useMemo(() => ({
    ask,
    navigate,
    newChat: () => navigate("chat", "new"),
    newNote: () => navigate("notes", "new"),
    newTask: () => navigate("tasks", "new"),
    openConversation: id => navigate("chat", id),
    openNote: id => navigate("notes", String(id)),
    openWorkspace: id => navigate("notes", `ws:${id}`),
    toggleFocus: () => setFocus(f => !f),
    toggleTheme: () => setTheme(t => (t === "dark" ? "light" : t === "light" ? "dark" : window.matchMedia("(prefers-color-scheme: dark)").matches ? "light" : "dark")),
    showQuote: () => setQuote(nextQuote()),
    voice: () => setVoiceOpen(true),
    capture: async text => {
      try { const r = await api.post("/api/capture", { text }); toast(r.type === "task" ? `Task added: ${r.task.title}` : "Saved to Notes"); loadCounts(); }
      catch (e) { toast(e.message, "bad"); }
    },
    openFile: async file => {
      try { await api.post("/api/files/open", { path: file.path }); toast(`Opened ${file.name}`); }
      catch (e) { toast(e.message, "bad"); }
    },
  }), [ask, navigate, setTheme, toast, loadCounts]);

  // Global shortcuts
  useEffect(() => {
    const onKey = e => {
      const mod = e.metaKey || e.ctrlKey;
      if (mod && e.key.toLowerCase() === "k") { e.preventDefault(); setPaletteOpen(o => !o); }
      else if (mod && e.key.toLowerCase() === "n" && !e.shiftKey) { e.preventDefault(); navigate("chat", "new"); }
      else if (mod && e.key === ".") { e.preventDefault(); setFocus(f => !f); }
      else if (mod && e.key === ",") { e.preventDefault(); navigate("settings"); }
      else if (mod && e.key.toLowerCase() === "j") { e.preventDefault(); setVoiceOpen(o => !o); }
      else if (e.key === "Escape" && focus && !paletteOpen) setFocus(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [navigate, focus, paletteOpen]);

  const clearIntent = useCallback(() => setIntent(null), []);
  const title = view === "chat" && conversationId
    ? conversations.find(c => c.id === conversationId)?.title || "Chat"
    : TITLES[view] || "Nexus";

  let content;
  switch (view) {
    case "chat":
      content = <Chat onVoiceMode={startVoice} conversationId={conversationId} setConversationId={setConversationId} pending={pending} clearPending={() => setPending(null)}
        onConversationsChanged={loadConversations} onGenerating={setGenerating} status={status} />;
      break;
    case "notes": content = <Notes intent={intent} clearIntent={clearIntent} onAsk={ask} />; break;
    case "tasks": content = <Tasks intent={intent} clearIntent={clearIntent} onChanged={loadCounts} />; break;
    case "documents": content = <Documents intent={intent} clearIntent={clearIntent} onAsk={ask} />; break;
    case "memory": content = <Memory />; break;
    case "media": content = <Media />; break;
    case "settings":
      content = <Settings section={settingsSection} setSection={setSettingsSection} theme={theme} setTheme={setTheme} status={status}
        quotesOn={quotesOn} setQuotesOn={setQuotesOn} onPreviewQuote={() => setQuote(nextQuote())}
        onProfileSaved={() => { loadProfile(); refreshStatus(); }} />;
      break;
    default:
      content = <Home go={navigate} onAsk={ask} onVoice={startVoice} status={status} refreshCounts={loadCounts} />;
  }

  return (
    <div className={`shell ${focus ? "focus-mode" : ""} ${navOpen ? "nav-open" : ""}`}>
      <Sidebar view={view} onNavigate={navigate} onNewChat={() => navigate("chat", "new")} onSearch={() => setPaletteOpen(true)}
        conversations={conversations} activeConversation={conversationId} onOpenConversation={id => navigate("chat", id)}
        profile={profile} counts={counts} />
      {navOpen && <div className="scrim" style={{ zIndex: 15 }} onClick={() => setNavOpen(false)} />}

      <main className="main">
        <header className="topbar">
          <button className="icon-btn menu-btn" onClick={() => setNavOpen(true)} aria-label="Open navigation"><Menu /></button>
          <h1>{title}</h1>
          <span className="spacer" />
          <StatusPill status={status} backendUp={backendUp} generating={generating} onClick={() => navigate("settings", "models")} />
          <button className="icon-btn" onClick={() => setPaletteOpen(true)} aria-label="Search (⌘K)" title="Search (⌘K)"><Search /></button>
          <button className={`icon-btn ${focus ? "on" : ""}`} onClick={() => setFocus(f => !f)} aria-label="Focus mode (⌘.)" title="Focus mode (⌘.)">
            {focus ? <Minimize2 /> : <Maximize2 />}
          </button>
        </header>

        {!backendUp && (
          <div className="notice error" style={{ margin: "12px 20px 0" }}>
            Nexus Engine isn't running. Open <strong>Nexus Engine</strong> from your Applications folder (it starts automatically at login), then reload.
          </div>
        )}

        <Suspense fallback={<div className="page" />}>{content}</Suspense>
      </main>

      <CommandPalette open={paletteOpen} onClose={() => setPaletteOpen(false)} actions={actions} />
      {quote && <QuoteToast quote={quote} onDone={() => setQuote(null)} />}
      <VoiceMode open={voiceOpen} onClose={() => { setVoiceOpen(false); loadConversations(); }} onConversation={() => {}} />
    </div>
  );
}

function QuoteToast({ quote, onDone }) {
  const [leaving, setLeaving] = useState(false);
  useEffect(() => {
    const t = setTimeout(() => setLeaving(true), 9000);
    return () => clearTimeout(t);
  }, [quote]);
  useEffect(() => { if (leaving) { const t = setTimeout(onDone, 380); return () => clearTimeout(t); } }, [leaving, onDone]);
  return (
    <aside className={`quote-toast ${leaving ? "leaving" : ""}`} role="status" key={quote.text}>
      <div className="top"><Sparkles size={13} /> A thought for right now
        <button className="close" onClick={() => setLeaving(true)} aria-label="Dismiss"><X size={14} /></button></div>
      <blockquote>“{quote.text}”</blockquote>
      <cite>{quote.by}</cite>
      <div className="timer" />
    </aside>
  );
}

function Launch({ onDone }) {
  const quotesOn = (() => { try { return JSON.parse(localStorage.getItem("nexus.quotes") ?? "true"); } catch { return true; } })();
  const [quote] = useState(() => (quotesOn ? nextQuote() : null));
  const [leaving, setLeaving] = useState(false);
  const leave = useCallback(() => setLeaving(true), []);
  useEffect(() => {
    const t = setTimeout(leave, quote ? 3600 : 1100);
    const onKey = () => leave();
    window.addEventListener("keydown", onKey);
    return () => { clearTimeout(t); window.removeEventListener("keydown", onKey); };
  }, [leave, quote]);
  useEffect(() => { if (leaving) { const t = setTimeout(onDone, 600); return () => clearTimeout(t); } }, [leaving, onDone]);
  return (
    <div className={`launch ${leaving ? "leaving" : ""}`} onClick={leave} aria-hidden="true">
      <Ember tendrils={14} sparks={30} />
      {quote && (
        <div className="launch-quote">
          <blockquote>“{quote.text}”</blockquote>
          <cite>{quote.by}</cite>
        </div>
      )}
      {quote && <div className="launch-hint">Click or press any key to begin</div>}
    </div>
  );
}

export default function App() {
  const [launched, setLaunched] = useState(false);
  return (
    <FeedbackProvider>
      {!launched && <Launch onDone={() => setLaunched(true)} />}
      <Shell />
    </FeedbackProvider>
  );
}
