import { useEffect, useState } from "react";
import { Check, Copy, Cpu, Download, Folder, HardDrive, Laptop, Lock, Mic, Monitor, Play, Plus, Smartphone, Trash2, User } from "lucide-react";
import { testVoice } from "../lib/voice";
import { api, copyText, formatBytes, stream } from "../lib/api";
import { Notice, Switch, useFeedback } from "../components/ui";

const SECTIONS = [
  { id: "profile", label: "Profile", icon: User },
  { id: "models", label: "AI models", icon: Cpu },
  { id: "voice", label: "Voice", icon: Mic },
  { id: "control", label: "Mac control", icon: Laptop },
  { id: "data", label: "Data access", icon: Folder },
  { id: "privacy", label: "Privacy", icon: Lock },
  { id: "iphone", label: "iPhone", icon: Smartphone },
  { id: "system", label: "This Mac", icon: HardDrive },
  { id: "appearance", label: "Appearance", icon: Monitor },
];

const PROFILE_FIELDS = [
  ["name", "Full name", "Your full name"],
  ["preferred_name", "What Nexus should call you", "First name or nickname"],
  ["devices", "Devices", "e.g. MacBook Air M4, iPhone 15"],
  ["academic_background", "Academic background", "Degree, college, current semester…"],
  ["career_objectives", "Career objectives", "Roles you're aiming for, industries, timelines"],
  ["active_projects", "Active projects", "What you're working on right now"],
  ["preferences", "How you like answers", "e.g. concise, with Indian examples, British spelling"],
  ["workflows", "Important workflows", "Weekly routines, how you study, how you plan"],
];

export default function Settings({ section, setSection, theme, setTheme, status, onProfileSaved, quotesOn, setQuotesOn, onPreviewQuote }) {
  const { toast } = useFeedback();
  const [profile, setProfile] = useState(null);
  const [settings, setSettings] = useState(null);
  const [models, setModels] = useState(null);
  const [system, setSystem] = useState(null);
  const [folder, setFolder] = useState("");
  const [error, setError] = useState("");
  const active = section || "profile";

  useEffect(() => {
    api.get("/api/profile").then(d => setProfile(d.profile)).catch(e => setError(e.message));
    api.get("/api/settings").then(setSettings).catch(() => {});
  }, []);
  useEffect(() => {
    if (active === "models") api.get("/api/models").then(setModels).catch(e => setModels({ error: e.message }));
    if (active === "system") api.get("/api/system").then(setSystem).catch(() => {});
  }, [active, status?.active_model]);

  const saveProfile = async e => {
    e.preventDefault();
    try { await api.put("/api/profile", profile); toast("Profile saved on this Mac"); onProfileSaved?.(); }
    catch (err) { setError(err.message); }
  };
  const updateSettings = async changes => {
    try { setSettings(await api.put("/api/settings", changes)); setError(""); return true; }
    catch (err) { setError(err.message); return false; }
  };
  const chooseModel = async name => {
    try { await api.post("/api/models/active", { model: name }); toast(`Switching to ${name}. Loading it into memory…`); setTimeout(() => api.get("/api/models").then(setModels), 600); }
    catch (err) { setError(err.message); }
  };
  const addFolder = async e => {
    e.preventDefault();
    if (!folder.trim()) return;
    if (await updateSettings({ allowed_folders: [...(settings.allowed_folders || []), folder.trim()] })) { setFolder(""); toast("Folder access granted"); }
  };

  return (
    <div className="page"><div className="page-inner view-enter">
      <div className="page-head"><div><h2>Settings</h2><p>Everything here is stored in the Nexus database on this Mac.</p></div></div>
      <Notice onClose={() => setError("")}>{error}</Notice>
      <div className="settings">
        <nav className="settings-nav">
          {SECTIONS.map(s => (
            <button key={s.id} className={`nav-item ${active === s.id ? "active" : ""}`} onClick={() => setSection(s.id)}><s.icon />{s.label}</button>
          ))}
        </nav>

        <div>
          {active === "profile" && profile && (
            <form className="panel panel-pad" onSubmit={saveProfile}>
              <div className="panel-title">Your profile</div>
              <p style={{ color: "var(--text-2)", fontSize: "var(--text-sm)", marginBottom: 16 }}>
                Nexus adds a short version of this to its instructions so it doesn't have to ask you the same things twice. It's used only when relevant, and never leaves this Mac.
              </p>
              <div className="grid-2">
                {PROFILE_FIELDS.slice(0, 3).map(([key, label, ph]) => (
                  <div className="field" key={key}><label htmlFor={`p-${key}`}>{label}</label>
                    <input id={`p-${key}`} className="input" value={profile[key] || ""} placeholder={ph} onChange={e => setProfile({ ...profile, [key]: e.target.value })} /></div>
                ))}
              </div>
              {PROFILE_FIELDS.slice(3).map(([key, label, ph]) => (
                <div className="field" key={key}><label htmlFor={`p-${key}`}>{label}</label>
                  <textarea id={`p-${key}`} className="textarea" rows={2} style={{ minHeight: 60 }} value={profile[key] || ""} placeholder={ph} onChange={e => setProfile({ ...profile, [key]: e.target.value })} /></div>
              ))}
              <button className="btn btn-primary">Save profile</button>
            </form>
          )}

          {active === "models" && (
            <>
              <RecommendedModels onUse={chooseModel} onChanged={() => api.get("/api/models").then(setModels).catch(() => {})} setError={setError} />
              <section className="panel panel-pad">
                <div className="panel-title">Chat model</div>
                {models?.error ? <Notice>{models.error}</Notice> : !models ? <p className="ctx-empty">Loading installed models…</p> : (
                  <>
                    {models.models.map(m => (
                      <button key={m.name} className={`model-row ${m.active ? "active" : ""}`} onClick={() => !m.active && chooseModel(m.name)}>
                        <div className="grow">
                          <strong>{shortName(m.name)}</strong>
                          <small>{m.parameter_size} parameters · {m.quantization} · {formatBytes(m.size_bytes)} on disk</small>
                        </div>
                        {m.loaded && <span className="chip good">In memory</span>}
                        {m.active && <span className="chip accent">Active</span>}
                      </button>
                    ))}
                    <p style={{ color: "var(--text-3)", fontSize: "var(--text-sm)", marginTop: 8 }}>
                      Smaller models answer faster and use less battery; larger ones reason better. Switching unloads the previous model to free memory.
                      Download recommended models above while online.
                    </p>
                  </>
                )}
              </section>
              <section className="panel panel-pad">
                <div className="panel-title">Performance</div>
                {settings && models?.models && (
                  <div className="grid-2">
                    <div className="field"><label htmlFor="qm">Fast & Balanced replies</label>
                      <select id="qm" className="select" value={settings.quick_model || ""} onChange={e => updateSettings({ quick_model: e.target.value })}>
                        <option value="">Automatic{status?.quick_model ? ` (${status.quick_model})` : ""}</option>
                        {models.models.map(m => <option key={m.name} value={m.name}>{m.name}</option>)}
                      </select>
                      <span className="hint">Automatic uses Qwen3.5 with thinking off, or a model that answers without thinking first — much quicker first word.</span></div>
                    <div className="field"><label htmlFor="dm">Thorough replies</label>
                      <select id="dm" className="select" value={settings.deep_model || ""} onChange={e => updateSettings({ deep_model: e.target.value })}>
                        <option value="">Active model{status?.active_model ? ` (${status.active_model})` : ""}</option>
                        {models.models.map(m => <option key={m.name} value={m.name}>{m.name}</option>)}
                      </select>
                      <span className="hint">Qwen3.5 thinks step by step here automatically. A larger model is more accurate but slower.</span></div>
                  </div>
                )}
                {settings && (
                  <>
                    <div className="field"><label htmlFor="ka">Keep the model loaded after the last message for</label>
                      <select id="ka" className="select" value={settings.keep_alive} onChange={e => updateSettings({ keep_alive: e.target.value })}>
                        <option value="5m">5 minutes (frees memory sooner)</option><option value="15m">15 minutes</option><option value="30m">30 minutes</option>
                        <option value="1h">1 hour</option><option value="4h">4 hours</option><option value="-1">Always (fastest replies)</option>
                      </select></div>
                    <div className="toggle-row">Load the model when Nexus starts <Switch checked={settings.warm_on_start !== false} onChange={v => updateSettings({ warm_on_start: v })} label="Warm on start" /></div>
                  </>
                )}
                <div className="kv"><span>Embedding model</span><span>{status?.embedding_model} {status?.embedding_ready ? "· installed" : "· not installed"}</span></div>
                <div className="kv"><span>Last generation speed</span><span>{status?.last_tokens_per_second ? `${status.last_tokens_per_second} tokens/s` : "—"}</span></div>
                <div className="kv"><span>Voice transcription</span><span>{status?.voice?.mlx_whisper ? "MLX Whisper (GPU)" : "faster-whisper (CPU)"}</span></div>
              </section>
            </>
          )}

          {active === "data" && settings && (
            <section className="panel panel-pad">
              <div className="panel-title">Folders Nexus may search</div>
              <p style={{ color: "var(--text-2)", fontSize: "var(--text-sm)", marginBottom: 14 }}>
                Nexus never scans your whole Mac. File search in ⌘K (“find my latest PDF”) only looks inside the folders listed here, and it only reads — it never moves, renames or deletes files.
              </p>
              {(settings.allowed_folders || []).length === 0 && <p className="ctx-empty" style={{ marginBottom: 12 }}>No folders granted yet.</p>}
              {(settings.allowed_folders || []).map(f => (
                <div className="row" key={f} style={{ padding: "8px 4px" }}>
                  <Folder size={16} color="var(--text-3)" /><span className="grow title" style={{ fontWeight: 500 }}>{f}</span>
                  <button className="icon-btn" aria-label={`Remove ${f}`} onClick={() => updateSettings({ allowed_folders: settings.allowed_folders.filter(x => x !== f) })}><Trash2 /></button>
                </div>
              ))}
              <form onSubmit={addFolder} style={{ display: "flex", gap: 8, marginTop: 12 }}>
                <input className="input" value={folder} onChange={e => setFolder(e.target.value)} placeholder="~/Documents/MBA" aria-label="Folder path" />
                <button className="btn btn-secondary"><Plus /> Grant access</button>
              </form>
              <p className="hint" style={{ fontSize: "var(--text-xs)", color: "var(--text-3)", marginTop: 8 }}>
                Tip: in Finder, select a folder and press ⌥⌘C to copy its path. If macOS asks whether Terminal or Python may access the folder, choose Allow.
              </p>
            </section>
          )}

          {active === "privacy" && settings && (
            <section className="panel panel-pad">
              <div className="panel-title">What Nexus uses</div>
              <div className="toggle-row">Use saved memories and notes in answers <Switch checked={settings.use_memories} onChange={v => updateSettings({ use_memories: v })} label="Use memories" /></div>
              <div className="toggle-row">Use indexed documents in answers <Switch checked={settings.use_documents} onChange={v => updateSettings({ use_documents: v })} label="Use documents" /></div>
              <div className="toggle-row">Show online/offline status (a connection check that sends no data) <Switch checked={settings.network_probe} onChange={v => updateSettings({ network_probe: v })} label="Network status" /></div>
              <div className="kv" style={{ marginTop: 10 }}><span>Cloud services used</span><span>None</span></div>
              <div className="kv"><span>AI inference</span><span>Ollama on 127.0.0.1</span></div>
              <div className="kv"><span>Where your data lives</span><span>backend/nexus_memory.db</span></div>
              <div className="kv"><span>Who can connect</span><span>Only this Mac</span></div>
            </section>
          )}

          {active === "iphone" && <IPhonePairing />}
          {active === "voice" && <VoiceSettings settings={settings} updateSettings={updateSettings} status={status} />}
          {active === "control" && <ControlSettings settings={settings} updateSettings={updateSettings} />}

          {active === "system" && (
            <section className="panel panel-pad">
              <div className="panel-title">This Mac</div>
              {!system ? <p className="ctx-empty">Reading system information…</p> : (
                <>
                  <div className="kv"><span>Chip</span><span>{system.os.chip || "—"}</span></div>
                  <div className="kv"><span>macOS</span><span>{system.os.macos_version || "—"}</span></div>
                  <div className="kv"><span>Memory</span><span>{system.memory.available ? `${formatBytes(system.memory.used)} of ${formatBytes(system.memory.total)} in use` : "—"}</span></div>
                  <div className="kv"><span>Disk</span><span>{formatBytes(system.disk.free)} free of {formatBytes(system.disk.total)}</span></div>
                  <div className="kv"><span>Battery</span><span>{system.battery.present ? `${system.battery.percent}% · ${system.battery.state}${system.battery.time_remaining ? ` · ${system.battery.time_remaining} left` : ""}` : "—"}</span></div>
                  <div className="kv"><span>Models in memory</span><span>{status?.loaded_models?.map(m => m.name).join(", ") || "None"}</span></div>
                  {system.suggestions.length > 0 && (
                    <div style={{ marginTop: 14 }}>{system.suggestions.map(s => <Notice key={s} kind="info">{s}</Notice>)}</div>
                  )}
                </>
              )}
            </section>
          )}

          {active === "appearance" && (
            <section className="panel panel-pad">
              <div className="panel-title">Appearance</div>
              <div className="segmented">
                {[["dark", "Dark"], ["light", "Light"], ["system", "Match macOS"]].map(([v, l]) => (
                  <button key={v} className={theme === v ? "on" : ""} onClick={() => setTheme(v)}>{l}</button>
                ))}
              </div>
              <div className="toggle-row" style={{ marginTop: 18 }}>
                Show a motivational quote when Nexus opens, and now and then while you work
                <Switch checked={quotesOn} onChange={setQuotesOn} label="Motivational quotes" />
              </div>
              {quotesOn && <button className="btn btn-secondary btn-sm" style={{ marginTop: 8 }} onClick={onPreviewQuote}>Show one now</button>}
              <p style={{ color: "var(--text-3)", fontSize: "var(--text-sm)", marginTop: 14 }}>Animations follow the Reduce Motion setting in macOS Accessibility.</p>
            </section>
          )}
        </div>
      </div>
    </div></div>
  );
}

function IPhonePairing() {
  const { toast, confirm } = useFeedback();
  const [info, setInfo] = useState(null);
  const [engine, setEngine] = useState(null);
  const [restarting, setRestarting] = useState(false);
  const [copied, setCopied] = useState("");
  const load = () => {
    api.get("/api/pairing").then(setInfo).catch(e => setInfo({ error: e.message }));
    api.get("/api/engine").then(setEngine).catch(() => setEngine(null));
  };
  useEffect(() => { load(); }, []);

  const copy = async url => {
    if (await copyText(url)) { setCopied(url); setTimeout(() => setCopied(""), 1600); }
  };
  const reset = async () => {
    if (!(await confirm({ title: "Disconnect all iPhones?", message: "Nexus creates a new pairing link. Any phone that was connected must pair again.", action: "Disconnect" }))) return;
    await api.post("/api/pairing/reset"); toast("All devices disconnected"); load();
  };
  const setAccess = async enabled => {
    setRestarting(true);
    try {
      await api.post("/api/engine/iphone", { enabled });
      // Nexus restarts itself; wait until it answers again with the new mode.
      for (let i = 0; i < 40; i++) {
        await new Promise(r => setTimeout(r, 750));
        try {
          const p = await api.get("/api/pairing");
          if (p.lan_enabled === enabled) { setInfo(p); break; }
        } catch { /* still restarting */ }
      }
      load();
      toast(enabled ? "Your iPhone can now connect" : "iPhone access turned off");
    } catch (e) { toast(e.message, "bad"); }
    finally { setRestarting(false); }
  };

  if (!info) return <section className="panel panel-pad"><p className="ctx-empty">Checking…</p></section>;
  if (info.error) {
    return (
      <section className="panel panel-pad">
        <div className="panel-title">iPhone</div>
        <p style={{ color: "var(--text-2)" }}>You're using Nexus from another device. Pairing settings are only shown on the Mac.</p>
      </section>
    );
  }
  return (
    <>
      <section className="panel panel-pad pairing">
        <div className="panel-title">Use Nexus on your iPhone</div>
        <p className="pair-lead">The Nexus iPhone app runs its own AI with no internet. When your iPhone and Mac share a Wi-Fi, they sync notes, tasks and memories — and the phone's browser can also use this Mac's bigger models.</p>

        <div className="toggle-row" style={{ padding: "4px 0 14px" }}>
          <span><strong>Let my iPhone connect over Wi-Fi</strong><br /><span className="muted">Only devices with your pairing link. Keeps the Mac awake while on.</span></span>
          {restarting ? <span className="muted">Restarting Nexus…</span>
            : <Switch checked={info.lan_enabled} onChange={setAccess} label="Let my iPhone connect" />}
        </div>
        {engine && !engine.can_restart && <Notice>nexus-engine.sh is missing from your NEXUS folder, so this can't be switched here.</Notice>}

        {info.lan_enabled && (
          <>
            <ol className="pair-steps">
              <li>Connect your iPhone to the <strong>same Wi-Fi</strong> as this Mac.</li>
              <li><strong>Copy</strong> the link below. With the same Apple ID on both, Universal Clipboard carries it to the phone — no internet needed.</li>
              <li>In the <strong>Nexus iPhone app</strong>: Settings → Sync with your Mac → Paste → Pair. Or paste it into Safari and choose Share → Add to Home Screen.</li>
            </ol>
            {info.urls.length === 0 ? (
              <p className="notice error">This Mac doesn't seem to be on a network. Connect to Wi-Fi and reopen this page.</p>
            ) : info.urls.map((url, i) => (
              <div className="pair-link" key={url}>
                <div className="grow">
                  <span className="muted">{i === 0 && info.addresses.local_name ? "Recommended — works even if your IP changes" : "If the first link doesn't work"}</span>
                  <code>{url}</code>
                </div>
                <button className="btn btn-primary btn-sm" onClick={() => copy(url)}>{copied === url ? <><Check /> Copied</> : <><Copy /> Copy</>}</button>
              </div>
            ))}
            <button className="btn btn-danger btn-sm" style={{ marginTop: 12 }} onClick={reset}>Disconnect all iPhones</button>
          </>
        )}
      </section>
    </>
  );
}

function VoiceSettings({ settings, updateSettings, status }) {
  const [info, setInfo] = useState(null);
  const [testing, setTesting] = useState("");
  const [error, setError] = useState("");
  const [engine, setEngine] = useState(null);
  const [models, setModels] = useState([]);
  const [upgrade, setUpgrade] = useState(null);
  const loadEngine = () => api.get("/api/voice/engine").then(setEngine).catch(() => {});
  useEffect(() => {
    api.get("/api/voice/voices").then(setInfo).catch(e => setError(e.message));
    loadEngine();
    api.get("/api/models").then(d => setModels(d.models || [])).catch(() => {});
  }, []);
  const runUpgrade = async () => {
    setUpgrade({ step: "Starting…" }); setError("");
    try {
      await stream("/api/voice/upgrade", undefined, e => setUpgrade(u => ({ ...u, ...e })));
    } catch (e) { setError(e.message); setUpgrade(null); }
    loadEngine();
  };
  if (!info || !settings) return <section className="panel panel-pad"><p className="ctx-empty">Loading voices…</p></section>;
  const current = settings.tts_voice || info.voice;
  const speed = settings.tts_speed || info.speed;
  const ready = info.status.engine === "kokoro";

  const sample = async voice => {
    setTesting(voice); setError("");
    try { await testVoice("Hello! I'm Nexus. How can I help you today?", voice, speed); }
    catch (e) { setError(e.message); }
    finally { setTimeout(() => setTesting(""), 2500); }
  };

  return (
    <>
      <section className="panel panel-pad">
        <div className="panel-title">Voice mode</div>
        <p style={{ color: "var(--text-2)", fontSize: "var(--text-sm)", marginBottom: 14 }}>
          Press <kbd>⌘J</kbd> anywhere in Nexus and just talk. Nexus hears when you stop, answers out loud, and keeps listening until you say “goodbye”.
          Everything runs on this Mac — free and offline.
        </p>
        <div className="kv"><span>Speech recognition</span><span>{engine?.speech?.parakeet ? "Parakeet TDT 0.6B · GPU" : status?.voice?.mlx_whisper ? "Whisper large-v3-turbo · GPU" : "Whisper · CPU"}</span></div>
        <div className="kv"><span>Spoken replies by</span><span>{engine?.model || "—"}</span></div>
        <div className="kv"><span>Voice</span><span>{ready ? "Kokoro (on this Mac)" : "macOS system voice (Kokoro not installed)"}</span></div>
        {!ready && <Notice kind="info">To get the natural Kokoro voice, run <code>backend/.venv/bin/python -m backend.setup_offline</code> in your NexusAI folder once while online.</Notice>}
        <Notice onClose={() => setError("")}>{error}</Notice>
      </section>

      <section className="panel panel-pad">
        <div className="panel-title">Faster voice</div>
        <p style={{ color: "var(--text-2)", fontSize: "var(--text-sm)", marginBottom: 12 }}>
          Parakeet (from Hugging Face) recognises speech several times faster than Whisper, and a small Qwen3.5 4B model answers out loud
          while Qwen3.5 9B stays for typed chat. Needs internet once (about 4 GB).
        </p>
        {upgrade && !upgrade.done && (
          <div className="progress" style={{ margin: "0 0 12px" }}>
            <span>{upgrade.step}</span>
            <div className="meter"><i style={{ width: `${upgrade.percent || 0}%`, background: "var(--accent)" }} /></div>
          </div>
        )}
        {upgrade?.done && upgrade.parakeet && (
          <Notice kind="info">Parakeet heard “{upgrade.parakeet.text}” in {upgrade.parakeet.ms} ms{upgrade.whisper ? ` (Whisper took ${upgrade.whisper.ms} ms)` : ""}.</Notice>
        )}
        <div className="field"><label htmlFor="vm">Model for spoken replies</label>
          <select id="vm" className="select" value={settings.voice_model || ""} onChange={e => { updateSettings({ voice_model: e.target.value }).then(loadEngine); }}>
            <option value="">Automatic (smallest fast model installed)</option>
            <option value="same">Same as chat</option>
            {models.map(m => <option key={m.name} value={m.name}>{m.name}</option>)}
          </select></div>
        <button className="btn btn-primary btn-sm" disabled={!!upgrade && !upgrade.done} onClick={runUpgrade}>
          {engine?.speech?.parakeet ? "Re-run setup and speed test" : "Set up faster voice"}
        </button>
      </section>

      <section className="panel panel-pad">
        <div className="panel-title">Choose a voice</div>
        <div className="voice-grid">
          {info.voices.map(v => (
            <div key={v.id} className={`voice-option ${current === v.id ? "active" : ""}`}>
              <button className="grow" onClick={() => updateSettings({ tts_voice: v.id })} disabled={!ready}>
                <strong>{v.label}</strong>
                <small>{v.accent} {v.gender}{v.id === "bm_george" ? " · Jarvis-like" : ""}</small>
              </button>
              <button className="icon-btn" onClick={() => sample(v.id)} disabled={!ready || !!testing} aria-label={`Hear ${v.label}`}>
                {testing === v.id ? <span className="orb thinking" style={{ width: 14, height: 14 }} /> : <Play />}
              </button>
            </div>
          ))}
        </div>
        <div className="field" style={{ marginTop: 16 }}>
          <label htmlFor="tts-speed">Speaking speed · {speed.toFixed(2)}×</label>
          <input id="tts-speed" className="range" style={{ maxWidth: "100%" }} type="range" min="0.8" max="1.3" step="0.05" value={speed}
            disabled={!ready} onChange={e => updateSettings({ tts_speed: Number(e.target.value) })} />
        </div>
      </section>
    </>
  );
}

function ControlSettings({ settings, updateSettings }) {
  const [tools, setTools] = useState([]);
  useEffect(() => { api.get("/api/actions").then(d => setTools(d.tools)).catch(() => {}); }, []);
  if (!settings) return null;
  const NAMES = {
    open_app: "Open apps", open_website: "Open websites", youtube: "Play or search YouTube", web_search: "Search the web",
    open_file: "Open files from granted folders", media: "Control Spotify / Music", set_volume: "Volume and mute",
    appearance: "Dark / light mode", reminder: "Create Apple Reminders", timer: "Timers", add_task: "Add Nexus tasks",
    add_note: "Save Nexus notes", mac_status: "Battery, memory, disk", lock_screen: "Lock the Mac", sleep_mac: "Sleep the Mac", quit_app: "Quit apps",
  };
  return (
    <>
      <section className="panel panel-pad">
        <div className="panel-title">Mac control</div>
        <div className="toggle-row">
          <span><strong>Let Nexus act on this Mac</strong><br /><span className="muted">Commands like “open YouTube”, “volume 30”, “remind me to call Ravi at 5”.</span></span>
          <Switch checked={settings.mac_control !== false} onChange={v => updateSettings({ mac_control: v })} label="Mac control" />
        </div>
        <p className="muted" style={{ marginTop: 10 }}>
          Common commands run instantly without the AI. Unusual phrasing is handed to the quick local model, which can only choose from the actions below.
          The first time Nexus controls Reminders, Spotify or appearance, macOS asks you to allow it once.
        </p>
      </section>
      <section className="panel panel-pad">
        <div className="panel-title">What Nexus can do</div>
        {tools.map(t => (
          <div className="kv" key={t.name}>
            <span>{NAMES[t.name] || t.name}</span>
            <span>{t.tier === "confirm" ? <span className="chip warn">Asks first</span> : <span className="chip good">Instant</span>}</span>
          </div>
        ))}
        <div className="kv"><span>Delete, move or rename files · type in other apps · run commands</span><span><span className="chip bad">Never</span></span></div>
      </section>
    </>
  );
}


const shortName = name => name.replace(":latest", "").replace(/^hf\.co\/[^/]+\//, "");

function RecommendedModels({ onUse, onChanged, setError }) {
  const [data, setData] = useState(null);
  const [pulling, setPulling] = useState(null); // { id, percent, status }
  const load = () => api.get("/api/models/recommended").then(setData).catch(() => setData({ models: [] }));
  useEffect(() => { load(); }, []);

  const download = async entry => {
    setPulling({ id: entry.id, percent: 0, status: "Starting…" });
    let installed = null;
    try {
      await stream("/api/models/pull", { id: entry.id }, e => {
        if (e.done) installed = e.model;
        else setPulling(p => ({ ...p, status: e.status || p.status, percent: e.percent ?? p.percent }));
      });
      if (installed) { await onUse(installed); onChanged(); }
    } catch (err) { setError(err.message); }
    setPulling(null);
    load();
  };

  if (!data?.models?.length) return null;
  return (
    <section className="panel panel-pad">
      <div className="panel-title">Recommended models</div>
      <p style={{ color: "var(--text-3)", fontSize: "var(--text-sm)", marginTop: -4, marginBottom: 12 }}>
        Picked from Hugging Face for Nexus. Your Mac has {data.ram_gb} GB of memory. Downloading needs internet once; after that they run fully offline.
      </p>
      {data.models.map(m => {
        const busy = pulling?.id === m.id;
        return (
          <div key={m.id} className={`model-row ${m.active ? "active" : ""}`}>
            <div className="grow">
              <strong>{m.name}</strong> {m.best && !m.active && <span className="chip accent">Best for this Mac</span>}
              <small>{m.summary}</small>
              <small>{formatBytes(m.download_bytes)} download · needs {m.min_ram_gb} GB memory · <a href={m.hf_url} target="_blank" rel="noreferrer">Hugging Face page</a></small>
              {busy && (
                <div className="progress" style={{ margin: "8px 0 0" }}>
                  <span>{pulling.status}</span>
                  <div className="meter"><i style={{ width: `${pulling.percent || 0}%`, background: "var(--accent)" }} /></div>
                  <span>{pulling.percent ? `${Math.round(pulling.percent)}%` : ""}</span>
                </div>
              )}
            </div>
            {m.active ? <span className="chip accent">Active</span>
              : m.installed_as ? <button className="btn btn-sm" onClick={() => onUse(m.installed_as)}>Use</button>
              : <button className="btn btn-sm btn-primary" disabled={!!pulling || !m.fits} title={m.fits ? "" : `Needs ${m.min_ram_gb} GB of memory`}
                  onClick={() => download(m)}><Download size={14} /> {m.fits ? "Download" : "Too big"}</button>}
          </div>
        );
      })}
    </section>
  );
}
