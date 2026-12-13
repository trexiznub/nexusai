import { useEffect, useState } from "react";
import { Music, Pause, Play, SkipBack, SkipForward, Volume2 } from "lucide-react";
import { api } from "../lib/api";
import { Notice } from "../components/ui";

const time = s => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

export default function Media() {
  const [player, setPlayer] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const load = async () => {
    try {
      const data = await api.get("/api/automation/spotify/status");
      if (!data.success) throw new Error(data.message || "Spotify isn't available.");
      setPlayer(data); setError("");
    } catch (e) { setError(/not running|-600|application/i.test(e.message) ? "Open the Spotify app on this Mac to control playback from Nexus." : e.message); }
  };
  useEffect(() => {
    load();
    const t = setInterval(() => !document.hidden && load(), 4000);
    return () => clearInterval(t);
  }, []);

  const act = async action => {
    setBusy(true);
    try { await api.post(`/api/automation/spotify/${action}`); await load(); }
    catch (e) { setError(e.message); } finally { setBusy(false); }
  };
  const setVolume = async v => {
    setPlayer(p => ({ ...p, volume: v }));
    try { await api.post(`/api/automation/spotify/volume?level=${v}`); } catch (e) { setError(e.message); }
  };

  const duration = (player?.duration || 0) / 1000;
  const position = player?.position || 0;

  return (
    <div className="page"><div className="page-inner narrow view-enter">
      <div className="page-head">
        <div><h2>Music</h2><p>Controls the Spotify app on this Mac through macOS automation. Playback itself streams from Spotify, so it needs internet.</p></div>
      </div>
      <Notice kind="info">{error}</Notice>
      <section className="panel panel-pad player">
        <div className="artwork"><Music /></div>
        <div>
          <h3>{player?.track || "Nothing playing"}</h3>
          <div className="artist">{player?.artist || "Start something in Spotify"}</div>
          <div style={{ color: "var(--text-3)", fontSize: "var(--text-sm)" }}>{player?.album}</div>
          <div className="progress">
            <span>{time(position)}</span>
            <div className="meter"><i style={{ width: `${duration ? Math.min(100, (position / duration) * 100) : 0}%`, background: "var(--accent)" }} /></div>
            <span>{time(duration)}</span>
          </div>
          <div className="transport">
            <button className="icon-btn" onClick={() => act("previous")} disabled={busy || !player} aria-label="Previous track"><SkipBack /></button>
            <button className="play" onClick={() => act(player?.playing ? "pause" : "play")} disabled={busy || !player} aria-label={player?.playing ? "Pause" : "Play"}>
              {player?.playing ? <Pause fill="currentColor" /> : <Play fill="currentColor" />}
            </button>
            <button className="icon-btn" onClick={() => act("next")} disabled={busy || !player} aria-label="Next track"><SkipForward /></button>
            <Volume2 size={16} color="var(--text-3)" style={{ marginLeft: 12 }} />
            <input className="range" type="range" min="0" max="100" value={player?.volume ?? 50} disabled={!player}
              onChange={e => setPlayer(p => ({ ...p, volume: Number(e.target.value) }))}
              onPointerUp={e => setVolume(Number(e.currentTarget.value))} onKeyUp={e => setVolume(Number(e.currentTarget.value))} aria-label="Volume" />
          </div>
        </div>
      </section>
    </div></div>
  );
}
