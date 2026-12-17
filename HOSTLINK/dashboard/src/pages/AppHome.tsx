import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useAuth } from "../App";
import { Battery } from "../components/Badges";
import { api } from "../services/api";
import { isComputer } from "../services/app";
import { useDevices } from "../services/useDevices";

/** The phone app's start screen: every device as a big card with one Connect button. */
export default function AppHome() {
  const { devices, error } = useDevices();
  const { user } = useAuth();
  const nav = useNavigate();
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  async function connect(id: string) {
    setBusy(id); setErr(null);
    try {
      const open = (await api.sessions({ device_id: id })).find((s) => s.state === "active" || s.state === "requested");
      const s = open ?? await api.startSession(id);
      nav(`/sessions/${s.id}`);
    } catch (e: any) { setErr(e.message); } finally { setBusy(null); }
  }

  const list = devices.filter((d) => d.status === "paired").sort((a, b) => Number(b.online) - Number(a.online));
  return (
    <div className="app-home">
      {(error || err) && <div className="error">{error || err}</div>}
      {list.map((d) => (
        <div key={d.id} className={`dev-card${d.online ? "" : " off"}`}>
          <div className="dev-icon">{isComputer(d.android_version) ? "💻" : "📱"}</div>
          <div className="dev-info">
            <div className="dev-name">{d.name}</div>
            <div className="muted small">
              <span className={`dot${d.online ? " on" : ""}`} /> {d.online ? "Online" : "Offline"} · {d.android_version || "–"} · <Battery d={d} />
            </div>
          </div>
          <button className="primary big" disabled={!d.online || busy !== null || user?.role === "viewer"} onClick={() => connect(d.id)}>
            {busy === d.id ? "…" : "Connect"}
          </button>
        </div>
      ))}
      {list.length === 0 && <div className="card muted">No devices yet. Open HOSTLINK on the laptop or the other phone and pair it.</div>}
      {user?.role === "admin" && <Link className="button" to="/pair">+ Add a device (show QR)</Link>}
      <p className="muted small">A device shows Online when its HOSTLINK app is running. Its owner presses Allow the first time.</p>
    </div>
  );
}
