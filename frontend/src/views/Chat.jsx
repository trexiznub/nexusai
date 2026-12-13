import { memo, useCallback, useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import { mdPlugins } from "../lib/markdown";
import { ArrowUp, BookOpen, Check, Copy, Database, Mic, Square, StickyNote, Volume2, VolumeX } from "lucide-react";
import { api, copyText, stream, WORKSPACES } from "../lib/api";
import { speak, stopSpeaking, useRecorder } from "../lib/hooks";
import { Orb, Switch, useFeedback } from "../components/ui";

const PROMPTS = [
  { title: "Plan my week", text: "Help me plan this week around my MBA classes, assignments and open tasks." },
  { title: "Explain a framework", text: "Explain the Triple Bottom Line with a recent Indian company example." },
  { title: "Case study analysis", text: "Give me a structure for analysing a sustainability case study for class discussion." },
  { title: "Interview practice", text: "Ask me five interview questions for a sustainability consulting internship, one at a time." },
];

const Message = memo(function Message({ message, onSpeak, speaking, onSaveNote }) {
  const [copied, setCopied] = useState(false);
  if (message.role === "user") {
    return <div className="msg user"><div className="bubble">{message.content}</div></div>;
  }
  const waiting = message.streaming && !message.content;
  const copy = async () => {
    await copyText(message.content);
    setCopied(true); setTimeout(() => setCopied(false), 1400);
  };
  const docs = (message.sources || []).filter(s => s.type === "document");
  const mems = (message.sources || []).filter(s => s.type !== "document");
  return (
    <div className="msg assistant">
      <Orb size={22} state={message.streaming ? "thinking" : ""} />
      <div className="body">
        {waiting ? (
          <div className="thinking-line">{message.status === "loading" ? "Loading the model into memory…" : message.status === "thinking" ? "Thinking it through…" : "Thinking…"}</div>
        ) : message.actions?.length ? null : (
          <div className={`md ${message.streaming ? "caret" : ""}`}>
            <ReactMarkdown remarkPlugins={mdPlugins}>{message.content}</ReactMarkdown>
          </div>
        )}
        {message.error && <div className="notice error" style={{ marginTop: 8 }}>{message.error}</div>}
        {message.actions?.length > 0 && <ActionCards actions={message.actions} />}
        {!message.streaming && (docs.length > 0 || mems.length > 0) && (
          <div className="sources">
            {docs.map((s, i) => <span className="chip accent" key={i} title={`Relevance ${Math.round(s.score * 100)}%`}><BookOpen />Source {i + 1}: {s.filename} · {s.location}</span>)}
            {mems.length > 0 && <span className="chip violet"><Database />{mems.length} memor{mems.length === 1 ? "y" : "ies"} & notes used</span>}
          </div>
        )}
        {!message.streaming && message.content && (
          <div className="msg-tools">
            <button className="icon-btn" onClick={copy} aria-label="Copy" title="Copy">{copied ? <Check /> : <Copy />}</button>
            <button className="icon-btn" onClick={() => onSpeak(message)} aria-label={speaking ? "Stop reading" : "Read aloud"} title={speaking ? "Stop reading" : "Read aloud"}>
              {speaking ? <VolumeX /> : <Volume2 />}
            </button>
            <button className="icon-btn" onClick={() => onSaveNote(message)} aria-label="Save as note" title="Save as note"><StickyNote /></button>
            {message.stats?.tokens_per_second && (
              <span className="stat">{message.stats.model?.replace(":latest", "")} · {message.stats.tokens_per_second} tok/s · first word {(message.stats.first_token_ms / 1000).toFixed(1)}s</span>
            )}
          </div>
        )}
      </div>
    </div>
  );
});

function ActionCards({ actions: initial }) {
  const [actions, setActions] = useState(initial);
  const resolve = async (action, approve) => {
    const result = await api.post(`/api/actions/${action.id}/${approve ? "confirm" : "cancel"}`).catch(e => ({ ok: false, say: e.message }));
    setActions(list => list.map(a => (a.id === action.id ? { ...a, needs_confirmation: false, ...result } : a)));
  };
  return (
    <div className="action-list">
      {actions.map((a, i) => (
        <div key={a.id || i} className={`action-card ${a.ok === false ? "failed" : ""}`}>
          <span className="action-dot" />
          <span className="grow">{a.needs_confirmation ? a.label : a.say}</span>
          {a.needs_confirmation && (
            <span className="action-buttons">
              <button className="btn btn-secondary btn-sm" onClick={() => resolve(a, false)}>Cancel</button>
              <button className="btn btn-primary btn-sm" onClick={() => resolve(a, true)}>Confirm</button>
            </span>
          )}
        </div>
      ))}
    </div>
  );
}

function VoiceBar({ recorder, talkMode, onStop, onCancel }) {
  const processing = recorder.state === "processing";
  return (
    <div className="voice-bar" role="status">
      <Orb size={26} state={processing ? "thinking" : "listening"} level={recorder.level} />
      <div className="label">
        {processing ? "Transcribing on this Mac…" : talkMode ? "Listening — Nexus will answer out loud" : "Listening…"}
        <small>{processing ? "Local Whisper model" : "Click stop when you're done"}</small>
      </div>
      {!processing && <div className="bars" aria-hidden="true">{recorder.bands.map((h, i) => <i key={i} style={{ "--h": h }} />)}</div>}
      {!processing && <button className="btn btn-secondary btn-sm" onClick={onCancel}>Cancel</button>}
      {!processing && <button className="btn btn-primary btn-sm" onClick={onStop}><Square size={12} /> Stop</button>}
    </div>
  );
}

export default function Chat({ onVoiceMode, conversationId, setConversationId, pending, clearPending, onConversationsChanged, onGenerating, status }) {
  const { toast } = useFeedback();
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState("");
  const [mode, setMode] = useState("balanced");
  const [busy, setBusy] = useState(false);
  const [speakingId, setSpeakingId] = useState(null);
  const [useMemories, setUseMemories] = useState(true);
  const [useDocuments, setUseDocuments] = useState(true);
  const [workspace, setWorkspace] = useState("");
  const [talkMode, setTalkMode] = useState(false);
  const recorder = useRecorder();
  const threadRef = useRef(null);
  const inputRef = useRef(null);
  const abortRef = useRef(null);
  const ownConversation = useRef(null); // id created by our own stream; don't reload it mid-stream
  const stick = useRef(true);

  // Load a conversation when the id changes from outside.
  useEffect(() => {
    if (!conversationId) { setMessages([]); return; }
    if (ownConversation.current === conversationId) { ownConversation.current = null; return; }
    api.get(`/api/conversations/${conversationId}`)
      .then(d => { setMessages(d.messages.map(m => ({ ...m, key: `m${m.id}` }))); setWorkspace(d.conversation.workspace || ""); })
      .catch(() => { setMessages([]); setConversationId(null); });
  }, [conversationId, setConversationId]);

  useEffect(() => {
    const el = threadRef.current;
    if (el && stick.current) el.scrollTop = el.scrollHeight;
  }, [messages]);

  const onScroll = () => {
    const el = threadRef.current;
    stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
  };

  const send = useCallback(async (text, { speakReply = false } = {}) => {
    const message = (text ?? "").trim();
    if (!message || busy) return;
    stopSpeaking(); setSpeakingId(null);
    const key = `a${Date.now()}`;
    setMessages(m => [...m, { key: `u${Date.now()}`, role: "user", content: message }, { key, role: "assistant", content: "", streaming: true }]);
    setInput("");
    setBusy(true); onGenerating?.(true);
    stick.current = true;

    const controller = new AbortController();
    abortRef.current = controller;
    let reply = "";
    let pendingFlush = false;
    const patch = changes => setMessages(m => m.map(x => (x.key === key ? { ...x, ...changes } : x)));
    const flush = () => { pendingFlush = false; patch({ content: reply }); };

    try {
      await stream("/api/chat", {
        message, mode, conversation_id: conversationId, workspace: workspace || null,
        use_memories: useMemories, use_documents: useDocuments,
      }, event => {
        if (event.conversation_id && event.conversation_id !== conversationId) {
          ownConversation.current = event.conversation_id;
          setConversationId(event.conversation_id);
        }
        if (event.status) patch({ status: event.status });
        if (event.reset) { reply = ""; patch({ content: "" }); } // model reasoning that slipped through
        if (event.notice) toast(event.notice, "bad");
        if (event.token) {
          reply += event.token;
          if (!pendingFlush) { pendingFlush = true; requestAnimationFrame(flush); } // batch renders per frame
        }
        if (event.sources) patch({ sources: event.sources });
        if (event.actions) patch({ actions: event.actions });
        if (event.stats) patch({ stats: event.stats });
      }, controller.signal);
      patch({ content: reply, streaming: false });
      if (speakReply && reply) { setSpeakingId(key); speak(reply, () => setSpeakingId(null)); }
    } catch (error) {
      const stopped = error.name === "AbortError";
      patch({ content: reply, streaming: false, error: stopped ? null : error.message });
    } finally {
      setBusy(false); onGenerating?.(false);
      abortRef.current = null;
      onConversationsChanged?.();
    }
  }, [busy, mode, conversationId, workspace, useMemories, useDocuments, setConversationId, onGenerating, onConversationsChanged, toast]);

  // Prompts handed over from Home / the command palette.
  useEffect(() => {
    if (!pending) return;
    if (pending.voice) startVoice(true);
    else if (pending.draft) { setInput(pending.text); setTimeout(() => inputRef.current?.focus(), 30); }
    else if (pending.text) send(pending.text);
    clearPending();
  }, [pending]); // eslint-disable-line react-hooks/exhaustive-deps

  const startVoice = async (talk = false) => {
    try { setTalkMode(talk); await recorder.start(); }
    catch (error) { toast(error.name === "NotAllowedError" ? "Microphone access was denied. Allow it in System Settings → Privacy & Security → Microphone." : error.message, "bad"); }
  };

  const finishVoice = async () => {
    const blob = await recorder.stop();
    if (!blob?.size) { recorder.reset(); return; }
    try {
      const form = new FormData();
      const ext = blob.type.includes("mp4") ? "m4a" : "webm";
      form.append("audio", blob, `voice.${ext}`);
      const result = await api.upload("/api/voice/transcribe", form);
      if (!result.text?.trim()) throw new Error("No speech was recognised. Try again a little closer to the microphone.");
      if (talkMode) send(result.text, { speakReply: true });
      else { setInput(i => (i.trim() ? `${i.trim()} ${result.text}` : result.text)); inputRef.current?.focus(); }
    } catch (error) {
      toast(error.message, "bad");
    } finally {
      recorder.reset();
    }
  };

  const cancelVoice = async () => { await recorder.stop(); recorder.reset(); };

  const onSpeak = useCallback(message => {
    if (speakingId === message.key) { stopSpeaking(); setSpeakingId(null); return; }
    setSpeakingId(message.key);
    if (!speak(message.content, () => setSpeakingId(null))) toast("Speech isn't available in this browser.", "bad");
  }, [speakingId, toast]);

  const onSaveNote = useCallback(async message => {
    const firstLine = message.content.split("\n").find(l => l.trim())?.replace(/[#*_`]/g, "").slice(0, 80) || "Saved answer";
    await api.post("/api/notes", { title: firstLine, content: message.content, workspace: workspace || "knowledge" });
    toast("Saved to Notes");
  }, [workspace, toast]);

  const onKeyDown = e => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send(input); }
  };

  // Auto-grow the composer.
  useEffect(() => {
    const el = inputRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 220)}px`;
  }, [input]);

  const last = [...messages].reverse().find(m => m.role === "assistant" && !m.streaming);
  const lastSources = last?.sources || [];
  const aiDown = status && status.ai_state === "unavailable";

  return (
    <div className="chat">
      <div className="chat-column">
        <div className="thread" ref={threadRef} onScroll={onScroll}>
          <div className="thread-inner">
            {messages.length === 0 ? (
              <div className="chat-welcome view-enter">
                <Orb size={44} />
                <h2>What are we working on?</h2>
                <p>Answers come from the model on this Mac, grounded in your notes, documents and memories when they're relevant.</p>
                <div className="prompt-grid">
                  {PROMPTS.map(p => (
                    <button key={p.title} className="prompt-card" onClick={() => send(p.text)}>
                      <strong>{p.title}</strong><span>{p.text}</span>
                    </button>
                  ))}
                </div>
              </div>
            ) : messages.map(m => (
              <Message key={m.key} message={m} onSpeak={onSpeak} speaking={speakingId === m.key} onSaveNote={onSaveNote} />
            ))}
          </div>
        </div>

        <div className="composer-wrap">
          {recorder.state !== "idle" && <VoiceBar recorder={recorder} talkMode={talkMode} onStop={finishVoice} onCancel={cancelVoice} />}
          <div className="composer">
            <textarea ref={inputRef} rows={1} value={input} onChange={e => setInput(e.target.value)} onKeyDown={onKeyDown}
              placeholder={aiDown ? "Ollama isn't running — open the Ollama app to chat" : "Message Nexus"} aria-label="Message" />
            <div className="composer-row">
              <select className="mode-select" value={mode} onChange={e => setMode(e.target.value)} aria-label="Response depth">
                <option value="fast">Fast</option>
                <option value="balanced">Balanced</option>
                <option value="deep">Thorough</option>
              </select>
              <button className="icon-btn" onClick={() => onVoiceMode?.()}
                disabled={busy || recorder.state !== "idle"} title="Voice mode (⌘J) — talk hands-free" aria-label="Open voice mode">
                <Volume2 />
              </button>
              <button className="icon-btn" onClick={() => startVoice(false)} disabled={busy || recorder.state !== "idle"} title="Dictate" aria-label="Dictate">
                <Mic />
              </button>
              <span className="spacer" />
              {busy ? (
                <button className="send-btn stop" onClick={() => abortRef.current?.abort()} aria-label="Stop generating"><Square size={12} fill="currentColor" /></button>
              ) : (
                <button className="send-btn" onClick={() => send(input)} disabled={!input.trim()} aria-label="Send"><ArrowUp /></button>
              )}
            </div>
          </div>
          <div className="composer-foot">Runs on this Mac. Nothing is sent to the internet.</div>
        </div>
      </div>

      <aside className="context-panel" aria-label="Conversation context">
        <div className="block">
          <h4>Context for this chat</h4>
          <div className="toggle-row">Use memories & notes <Switch checked={useMemories} onChange={setUseMemories} label="Use memories and notes" /></div>
          <div className="toggle-row">Use documents <Switch checked={useDocuments} onChange={setUseDocuments} label="Use documents" /></div>
          <div className="field" style={{ marginTop: 10 }}>
            <label htmlFor="ws">Workspace</label>
            <select id="ws" className="select" value={workspace} onChange={e => {
              setWorkspace(e.target.value);
              if (conversationId) api.patch(`/api/conversations/${conversationId}`, { workspace: e.target.value || "personal" }).then(onConversationsChanged);
            }}>
              <option value="">General</option>
              {WORKSPACES.map(w => <option key={w.id} value={w.id}>{w.label}</option>)}
            </select>
          </div>
        </div>
        <div className="block">
          <h4>Used in the last answer</h4>
          {lastSources.length === 0 ? (
            <p className="ctx-empty">Nothing from your knowledge base was relevant, so Nexus answered from the model alone.</p>
          ) : lastSources.map((s, i) => (
            <div className="ctx-item" key={i}>
              <strong>{s.type === "document" ? s.filename : s.label}</strong>
              <span>{s.type === "document" ? `${s.location} · ` : s.type === "memory" ? "Memory · " : "Note · "}{Math.round(s.score * 100)}% match</span>
            </div>
          ))}
        </div>
      </aside>
    </div>
  );
}
