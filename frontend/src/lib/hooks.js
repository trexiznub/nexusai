import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api";

/** Poll /api/status; pauses while the window is hidden to save battery. */
export function useStatus(intervalMs = 8000) {
  const [status, setStatus] = useState(null);
  const [backendUp, setBackendUp] = useState(true);
  const refresh = useCallback(async () => {
    try {
      setStatus(await api.get("/api/status"));
      setBackendUp(true);
    } catch {
      setBackendUp(false);
    }
  }, []);
  useEffect(() => {
    refresh();
    let timer = setInterval(refresh, intervalMs);
    const onVisibility = () => {
      clearInterval(timer);
      if (!document.hidden) { refresh(); timer = setInterval(refresh, intervalMs); }
    };
    document.addEventListener("visibilitychange", onVisibility);
    return () => { clearInterval(timer); document.removeEventListener("visibilitychange", onVisibility); };
  }, [refresh, intervalMs]);
  return { status, backendUp, refresh };
}

/** Local per-device preference (theme, last view). Never personal data. */
export function usePref(key, initial) {
  const [value, setValue] = useState(() => {
    try { const v = localStorage.getItem(`nexus.${key}`); return v === null ? initial : JSON.parse(v); }
    catch { return initial; }
  });
  useEffect(() => {
    try { localStorage.setItem(`nexus.${key}`, JSON.stringify(value)); } catch { /* storage unavailable */ }
  }, [key, value]);
  return [value, setValue];
}

export function useDebounced(value, delay = 200) {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => { const t = setTimeout(() => setDebounced(value), delay); return () => clearTimeout(t); }, [value, delay]);
  return debounced;
}

/**
 * Microphone recorder with a live input level (0–1) for the orb visualiser.
 * Audio is sent only to the local backend for Whisper transcription.
 */
export function useRecorder() {
  const [state, setState] = useState("idle"); // idle | recording | processing
  const [level, setLevel] = useState(0);
  const [bands, setBands] = useState(() => new Array(14).fill(0));
  const refs = useRef({});

  const stopMeter = () => {
    cancelAnimationFrame(refs.current.raf);
    refs.current.ctx?.close().catch(() => {});
    setLevel(0);
    setBands(new Array(14).fill(0));
  };

  const start = useCallback(async () => {
    if (!navigator.mediaDevices?.getUserMedia) {
      throw new Error(window.isSecureContext
        ? "Microphone access isn't available in this browser."
        : "On iPhone, tap the microphone key on your keyboard to dictate. Safari only allows direct microphone access on the Mac itself.");
    }
    const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
    const mime = MediaRecorder.isTypeSupported("audio/webm;codecs=opus") ? "audio/webm;codecs=opus"
      : MediaRecorder.isTypeSupported("audio/mp4") ? "audio/mp4" : "";
    const recorder = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined);
    const chunks = [];
    recorder.ondataavailable = e => e.data.size && chunks.push(e.data);

    const ctx = new AudioContext();
    const analyser = ctx.createAnalyser();
    analyser.fftSize = 256;
    ctx.createMediaStreamSource(stream).connect(analyser);
    const data = new Uint8Array(analyser.frequencyBinCount);
    const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const tick = () => {
      analyser.getByteFrequencyData(data);
      let sum = 0;
      for (let i = 0; i < data.length; i++) sum += data[i];
      const avg = sum / data.length / 255;
      setLevel(reduceMotion ? 0 : Math.min(1, avg * 2.6));
      const step = Math.floor(data.length / 2 / 14);
      setBands(Array.from({ length: 14 }, (_, i) => Math.min(1, (data[i * step + 2] / 255) * 1.4)));
      refs.current.raf = requestAnimationFrame(tick);
    };
    tick();

    refs.current = { ...refs.current, recorder, stream, chunks, ctx };
    recorder.start();
    setState("recording");
  }, []);

  const stop = useCallback(() => new Promise(resolve => {
    const { recorder, stream, chunks } = refs.current;
    if (!recorder || recorder.state === "inactive") return resolve(null);
    recorder.onstop = () => {
      stream.getTracks().forEach(t => t.stop());
      stopMeter();
      resolve(new Blob(chunks, { type: recorder.mimeType }));
    };
    recorder.stop();
    setState("processing");
  }), []);

  const reset = useCallback(() => setState("idle"), []);
  useEffect(() => () => { stopMeter(); refs.current.stream?.getTracks().forEach(t => t.stop()); }, []);
  return { state, level, bands, start, stop, reset };
}

/** On-device text-to-speech using macOS system voices via the Web Speech API. */
export function speak(text, onEnd) {
  if (!("speechSynthesis" in window)) return false;
  window.speechSynthesis.cancel();
  const clean = text.replace(/```[\s\S]*?```/g, " code block ").replace(/[#*_`>|]/g, "").replace(/\[Source \d+\]/g, "");
  const utterance = new SpeechSynthesisUtterance(clean);
  const voices = window.speechSynthesis.getVoices();
  utterance.voice = voices.find(v => v.localService && /en-(GB|IN|US)/.test(v.lang) && /Premium|Enhanced|Siri/i.test(v.name))
    || voices.find(v => v.localService && v.lang.startsWith("en")) || null;
  utterance.rate = 1.02;
  utterance.onend = onEnd;
  window.speechSynthesis.speak(utterance);
  return true;
}
export const stopSpeaking = () => window.speechSynthesis?.cancel();
