// Voice engine for the Jarvis-style mode: hands-free listening with voice-activity
// detection, WAV encoding for GPU Whisper, and gap-free Kokoro playback that starts
// with the first sentence of a reply.

import { API } from "./api";

/* ---------------- Listening (mic → utterances) ---------------- */

export async function startListener({ onLevel, onSpeechStart, onUtterance }) {
  if (!navigator.mediaDevices?.getUserMedia) {
    throw new Error(window.isSecureContext
      ? "Microphone access isn't available in this browser."
      : "Voice mode needs the Mac. On iPhone, use the Nexus app.");
  }
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
  });
  const ctx = new AudioContext();
  await ctx.resume();
  const source = ctx.createMediaStreamSource(stream);
  const processor = ctx.createScriptProcessor(2048, 1, 1);
  const mute = ctx.createGain();
  mute.gain.value = 0;
  source.connect(processor);
  processor.connect(mute);
  mute.connect(ctx.destination); // keeps the processor running in Safari, silently

  const state = { paused: false, speaking: false, chunks: [], preroll: [], noise: 0.004, speechMs: 0, silenceMs: 0, totalMs: 0 };
  const frameMs = (2048 / ctx.sampleRate) * 1000;

  const finish = () => {
    const chunks = state.chunks;
    Object.assign(state, { speaking: false, paused: true, chunks: [], preroll: [], speechMs: 0, silenceMs: 0, totalMs: 0 });
    if (chunks.length) onUtterance(encodeWav(chunks, ctx.sampleRate));
  };

  processor.onaudioprocess = event => {
    const input = event.inputBuffer.getChannelData(0);
    let sum = 0;
    for (let i = 0; i < input.length; i++) sum += input[i] * input[i];
    const rms = Math.sqrt(sum / input.length);
    onLevel?.(Math.min(1, rms * 9));
    if (state.paused) return;

    const threshold = Math.max(0.012, state.noise * 3.2);
    const frame = new Float32Array(input);
    if (!state.speaking) {
      state.preroll.push(frame);
      if (state.preroll.length > 8) state.preroll.shift(); // ~350 ms before speech starts
      if (rms > threshold) {
        state.speechMs += frameMs;
        if (state.speechMs > 110) {
          state.speaking = true;
          state.chunks = [...state.preroll];
          onSpeechStart?.();
        }
      } else {
        state.speechMs = 0;
        state.noise = state.noise * 0.96 + rms * 0.04; // adapt to the room
      }
      return;
    }
    state.chunks.push(frame);
    state.totalMs += frameMs;
    state.silenceMs = rms < threshold * 0.75 ? state.silenceMs + frameMs : 0;
    if (state.silenceMs > 720 || state.totalMs > 20000) finish();
  };

  return {
    pause() { Object.assign(state, { paused: true, speaking: false, chunks: [], preroll: [], speechMs: 0, silenceMs: 0, totalMs: 0 }); },
    resume() { Object.assign(state, { paused: false, speechMs: 0, silenceMs: 0 }); },
    stop() {
      processor.onaudioprocess = null;
      try { source.disconnect(); processor.disconnect(); mute.disconnect(); } catch { /* already closed */ }
      stream.getTracks().forEach(t => t.stop());
      ctx.close().catch(() => {});
    },
  };
}

/** Float32 chunks at any rate → 16 kHz mono 16-bit WAV (what Whisper wants). */
export function encodeWav(chunks, inputRate) {
  const length = chunks.reduce((n, c) => n + c.length, 0);
  const merged = new Float32Array(length);
  let offset = 0;
  for (const c of chunks) { merged.set(c, offset); offset += c.length; }
  const ratio = inputRate / 16000;
  const outLength = Math.floor(length / ratio);
  const pcm = new Int16Array(outLength);
  for (let i = 0; i < outLength; i++) {
    const start = Math.floor(i * ratio), end = Math.min(length, Math.floor((i + 1) * ratio));
    let sum = 0;
    for (let j = start; j < end; j++) sum += merged[j];
    const v = Math.max(-1, Math.min(1, sum / Math.max(1, end - start)));
    pcm[i] = v < 0 ? v * 0x8000 : v * 0x7fff;
  }
  const buffer = new ArrayBuffer(44 + pcm.length * 2);
  const view = new DataView(buffer);
  const write = (o, s) => { for (let i = 0; i < s.length; i++) view.setUint8(o + i, s.charCodeAt(i)); };
  write(0, "RIFF"); view.setUint32(4, 36 + pcm.length * 2, true); write(8, "WAVE");
  write(12, "fmt "); view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
  view.setUint32(24, 16000, true); view.setUint32(28, 32000, true); view.setUint16(32, 2, true); view.setUint16(34, 16, true);
  write(36, "data"); view.setUint32(40, pcm.length * 2, true);
  new Int16Array(buffer, 44).set(pcm);
  return new Blob([buffer], { type: "audio/wav" });
}

/* ---------------- Sentence splitting for early speech ---------------- */

/** Splits finished sentences off the front of a growing reply. The first one may be short (fast start). */
export function takeSentences(buffer, isFirst) {
  const out = [];
  let rest = buffer;
  const boundary = /([.!?…]+["'”’)\]]*)(\s+)|\n{1,}/g;
  let match, last = 0, pending = "";
  while ((match = boundary.exec(buffer))) {
    const end = match.index + match[0].length;
    const piece = pending + buffer.slice(last, end);
    last = end;
    const min = out.length === 0 && isFirst ? 8 : 40;
    if (piece.trim().length >= min) { out.push(piece.trim()); pending = ""; }
    else pending = piece;
  }
  rest = pending + buffer.slice(last);
  return [out, rest];
}

/* ---------------- Speaking (Kokoro, gap-free queue) ---------------- */

export class SpeechQueue {
  constructor({ onLevel, onIdle } = {}) {
    this.onLevel = onLevel;
    this.onIdle = onIdle;
    this.items = [];
    this.playing = false;
    this.fallback = false;
    this.ctx = new AudioContext();
    this.analyser = this.ctx.createAnalyser();
    this.analyser.fftSize = 256;
    this.analyser.connect(this.ctx.destination);
    this.data = new Uint8Array(this.analyser.frequencyBinCount);
    this.generation = 0;
  }

  get busy() { return this.playing || this.items.length > 0; }

  enqueue(text) {
    if (!text.trim()) return;
    this.ctx.resume();
    this.items.push({ text, audio: this.fetchAudio(text) }); // fetch now, play in order
    if (!this.playing) this.playNext();
  }

  async fetchAudio(text) {
    if (this.fallback) return null;
    try {
      const response = await fetch(`${API}/api/voice/speak`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text }),
      });
      if (response.status === 503) { this.fallback = true; return null; }
      if (!response.ok) return null;
      return await this.ctx.decodeAudioData(await response.arrayBuffer());
    } catch { return null; }
  }

  async playNext() {
    const generation = this.generation;
    const item = this.items.shift();
    if (!item) { this.playing = false; this.onLevel?.(0); this.onIdle?.(); return; }
    this.playing = true;
    const audio = await item.audio;
    if (generation !== this.generation) return;
    if (!audio) { await speakWithSystemVoice(item.text); if (generation === this.generation) this.playNext(); return; }
    const source = this.ctx.createBufferSource();
    source.buffer = audio;
    source.connect(this.analyser);
    this.current = source;
    source.onended = () => { if (generation === this.generation) this.playNext(); };
    source.start();
    const meter = () => {
      if (this.current !== source || generation !== this.generation) return;
      this.analyser.getByteFrequencyData(this.data);
      let sum = 0;
      for (let i = 0; i < this.data.length; i++) sum += this.data[i];
      this.onLevel?.(Math.min(1, (sum / this.data.length / 255) * 2.4));
      requestAnimationFrame(meter);
    };
    meter();
  }

  stop() {
    this.generation += 1;
    this.items = [];
    try { this.current?.stop(); } catch { /* already stopped */ }
    this.current = null;
    this.playing = false;
    window.speechSynthesis?.cancel();
    this.onLevel?.(0);
  }

  close() { this.stop(); this.ctx.close().catch(() => {}); }
}

/** Fallback when Kokoro isn't installed: macOS system voice through the browser. */
function speakWithSystemVoice(text) {
  return new Promise(resolve => {
    if (!("speechSynthesis" in window)) return resolve();
    const u = new SpeechSynthesisUtterance(text.replace(/[*_`#>|]/g, ""));
    const voices = window.speechSynthesis.getVoices();
    u.voice = voices.find(v => v.localService && /en-GB/.test(v.lang)) || voices.find(v => v.localService && v.lang.startsWith("en")) || null;
    u.onend = resolve;
    u.onerror = resolve;
    window.speechSynthesis.speak(u);
  });
}

export async function testVoice(text, voice, speed) {
  const ctx = new AudioContext();
  const response = await fetch(`${API}/api/voice/speak`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text, voice, speed }),
  });
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new Error(data.detail || "Voice test failed.");
  }
  const audio = await ctx.decodeAudioData(await response.arrayBuffer());
  const source = ctx.createBufferSource();
  source.buffer = audio;
  source.connect(ctx.destination);
  source.onended = () => ctx.close();
  source.start();
}
