import { useCallback, useEffect, useRef, useState } from "react";
import { Check, Mic, MicOff, X } from "lucide-react";
import { api, stream } from "../lib/api";
import { SpeechQueue, startListener, takeSentences } from "../lib/voice";
import Ember from "./Ember";

const PHASE_TEXT = {
  starting: "Starting the microphone…",
  listening: "Listening",
  hearing: "Listening",
  transcribing: "Got it…",
  thinking: "Thinking…",
  speaking: "Speaking — tap the ember to interrupt",
  muted: "Microphone paused",
  error: "Something went wrong",
};

const YES = /^(yes|yeah|yep|confirm|do it|go ahead|sure|ok(ay)?|please do)\b/i;
const NO = /^(no|nope|cancel|don't|do not|stop|never ?mind)\b/i;
const BYE = /^(goodbye|bye|stop listening|that's all|exit voice( mode)?|thank you,? that's all)\b/i;

/**
 * Hands-free, Jarvis-style conversation:
 * listen (auto end-of-speech) → transcribe on the GPU → stream the answer →
 * speak sentence by sentence with Kokoro → listen again.
 */
export default function VoiceMode({ open, onClose, onConversation }) {
  const [phase, setPhase] = useState("starting");
  const [level, setLevel] = useState(0);
  const [heard, setHeard] = useState("");
  const [reply, setReply] = useState("");
  const [actions, setActions] = useState([]);
  const [error, setError] = useState("");
  const [muted, setMuted] = useState(false);

  const listener = useRef(null);
  const queue = useRef(null);
  const conversation = useRef(null);
  const streamDone = useRef(true);
  const abort = useRef(null);
  const pendingConfirm = useRef(null);
  const phaseRef = useRef(phase);
  phaseRef.current = phase;

  const listen = useCallback(() => {
    if (!listener.current) return;
    setPhase(muted ? "muted" : "listening");
    if (!muted) listener.current.resume();
  }, [muted]);

  const maybeListenAgain = useCallback(() => {
    if (streamDone.current && !queue.current?.busy) listen();
  }, [listen]);

  const say = useCallback(text => {
    setPhase("speaking");
    queue.current?.enqueue(text);
  }, []);

  const resolveConfirmation = useCallback(async (approve) => {
    const action = pendingConfirm.current;
    if (!action) return;
    pendingConfirm.current = null;
    const result = await api.post(`/api/actions/${action.id}/${approve ? "confirm" : "cancel"}`).catch(e => ({ ok: false, say: e.message }));
    setActions(list => list.map(a => (a.id === action.id ? { ...a, needs_confirmation: false, ...result } : a)));
    setReply(result.say);
    streamDone.current = true;
    say(result.say);
  }, [say]);

  const ask = useCallback(async text => {
    setHeard(text);
    setReply("");
    setActions([]);
    setPhase("thinking");
    streamDone.current = false;
    const controller = new AbortController();
    abort.current = controller;
    let full = "", buffer = "", first = true;
    try {
      await stream("/api/chat", { message: text, mode: "fast", voice: true, conversation_id: conversation.current }, event => {
        if (event.conversation_id) { conversation.current = event.conversation_id; onConversation?.(event.conversation_id); }
        if (event.actions) {
          setActions(event.actions);
          pendingConfirm.current = event.actions.find(a => a.needs_confirmation) || null;
        }
        if (event.reset) { full = ""; buffer = ""; setReply(""); }
        if (event.token) {
          full += event.token;
          buffer += event.token;
          setReply(full);
          const [sentences, rest] = takeSentences(buffer, first);
          buffer = rest;
          for (const sentence of sentences) { say(sentence); first = false; }
        }
      }, controller.signal);
      if (buffer.trim()) say(buffer.trim());
    } catch (e) {
      if (e.name !== "AbortError") { setError(e.message); say("Sorry, something went wrong."); }
    } finally {
      streamDone.current = true;
      abort.current = null;
      maybeListenAgain();
    }
  }, [say, maybeListenAgain, onConversation]);

  const onUtterance = useCallback(async wav => {
    setPhase("transcribing");
    try {
      const form = new FormData();
      form.append("audio", wav, "voice.wav");
      const { text } = await api.upload("/api/voice/transcribe", form);
      const spoken = (text || "").trim();
      if (!spoken || spoken.length < 2 || /^\W+$/.test(spoken)) { listen(); return; }
      if (pendingConfirm.current && YES.test(spoken)) { setHeard(spoken); return resolveConfirmation(true); }
      if (pendingConfirm.current && NO.test(spoken)) { setHeard(spoken); return resolveConfirmation(false); }
      if (BYE.test(spoken)) { setHeard(spoken); streamDone.current = true; say("Talk soon."); setTimeout(onClose, 1400); return; }
      ask(spoken);
    } catch (e) {
      setError(e.message);
      listen();
    }
  }, [ask, listen, onClose, resolveConfirmation, say]);

  // Start / stop the whole loop with the overlay.
  useEffect(() => {
    if (!open) return undefined;
    let cancelled = false;
    setPhase("starting"); setHeard(""); setReply(""); setActions([]); setError("");
    conversation.current = null;
    api.post("/api/voice/warm").catch(() => {}); // load the voice brain + speech model while you start talking
    queue.current = new SpeechQueue({
      onLevel: v => phaseRef.current === "speaking" && setLevel(v),
      onIdle: () => maybeListenAgainRef.current(),
    });
    startListener({
      onLevel: v => (phaseRef.current === "listening" || phaseRef.current === "hearing") && setLevel(v),
      onSpeechStart: () => setPhase("hearing"),
      onUtterance: wav => onUtteranceRef.current(wav),
    }).then(l => {
      if (cancelled) { l.stop(); return; }
      listener.current = l;
      setPhase("listening");
    }).catch(e => {
      setError(e.name === "NotAllowedError"
        ? "Microphone access is blocked. Allow it for Nexus in System Settings → Privacy & Security → Microphone (or in Safari's settings for this site)."
        : e.message);
      setPhase("error");
    });
    return () => {
      cancelled = true;
      abort.current?.abort();
      listener.current?.stop(); listener.current = null;
      queue.current?.close(); queue.current = null;
    };
  }, [open]);

  // Keep the latest callbacks reachable from long-lived audio handlers.
  const onUtteranceRef = useRef(onUtterance);
  onUtteranceRef.current = onUtterance;
  const maybeListenAgainRef = useRef(maybeListenAgain);
  maybeListenAgainRef.current = maybeListenAgain;

  useEffect(() => {
    if (!open) return undefined;
    const onKey = e => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  const interrupt = () => {
    if (phaseRef.current === "speaking" || phaseRef.current === "thinking") {
      abort.current?.abort();
      queue.current?.stop();
      streamDone.current = true;
      listen();
    }
  };

  const toggleMute = () => {
    setMuted(m => {
      const next = !m;
      if (next) { listener.current?.pause(); setPhase("muted"); }
      else if (!queue.current?.busy) { listener.current?.resume(); setPhase("listening"); }
      return next;
    });
  };

  if (!open) return null;
  const active = phase === "hearing" || phase === "speaking";

  return (
    <div className="voice-mode" role="dialog" aria-modal="true" aria-label="Voice conversation">
      <button className="voice-close icon-btn" onClick={onClose} aria-label="End voice conversation (Esc)"><X /></button>

      <button className={`voice-stage ${active ? "active" : ""} phase-${phase}`} onClick={interrupt} aria-label={PHASE_TEXT[phase]}>
        <Ember level={level} className="voice-ember" />
      </button>

      <div className="voice-copy" aria-live="polite">
        <div className={`voice-phase ${phase}`}><i />{error && phase === "error" ? "Voice is unavailable" : PHASE_TEXT[phase]}</div>
        {heard && <p className="voice-heard">“{heard}”</p>}
        {reply && <p className="voice-reply">{reply}</p>}
        {actions.length > 0 && (
          <div className="voice-actions">
            {actions.map((a, i) => (
              <div key={a.id || i} className={`action-card ${a.ok === false ? "failed" : ""}`}>
                <span>{a.needs_confirmation ? a.label : a.say}</span>
                {a.needs_confirmation && (
                  <span className="action-buttons">
                    <button className="btn btn-secondary btn-sm" onClick={() => resolveConfirmation(false)}>Cancel</button>
                    <button className="btn btn-primary btn-sm" onClick={() => resolveConfirmation(true)}><Check /> Confirm</button>
                  </span>
                )}
              </div>
            ))}
            {pendingConfirm.current && <p className="muted">Or just say “yes” or “cancel”.</p>}
          </div>
        )}
        {error && <p className="voice-error">{error}</p>}
      </div>

      <div className="voice-controls">
        <button className={`voice-mic ${muted ? "off" : ""}`} onClick={toggleMute} aria-label={muted ? "Unmute microphone" : "Mute microphone"}>
          {muted ? <MicOff /> : <Mic />}
        </button>
        <p className="muted">Try “open YouTube”, “play lo-fi on YouTube”, “remind me to call Ravi at 5”, or just ask. Say “goodbye” to finish.</p>
      </div>
    </div>
  );
}
