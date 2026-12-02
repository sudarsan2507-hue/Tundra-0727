import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useAuth } from "../App";
import DevicePanel from "../components/DevicePanel";
import RemoteScreen from "../components/RemoteScreen";
import { api } from "../services/api";
import { live } from "../services/live";
import type { Device, RemoteSession } from "../services/types";

export default function SessionPage() {
  const { id = "" } = useParams();
  const { user } = useAuth();
  const [s, setS] = useState<RemoteSession | null>(null);
  const [device, setDevice] = useState<Device | null>(null);
  const [now, setNow] = useState(Date.now());
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.session(id).then((x) => { setS(x); api.device(x.device_id).then(setDevice); }).catch((e) => setError(e.message));
    live.join(id);
    const off = live.on("session.updated", (e) => { if (e.session.id === id) setS(e.session); });
    const offD = live.on("device.updated", (e) => setDevice((d) => (d && d.id === e.device.id ? { ...d, ...e.device } : d)));
    const t = window.setInterval(() => setNow(Date.now()), 1000);
    return () => { live.leave(id); off(); offD(); window.clearInterval(t); };
  }, [id]);

  if (!s) return error ? <div className="error">{error}</div> : <div className="muted">Loading…</div>;
  const active = s.state === "active";
  const canDrive = user?.role === "admin" || (user?.role === "operator" && s.user_id === user.id);
  const elapsed = s.started_at ? Math.round(((s.ended_at ? new Date(s.ended_at).getTime() : now) - new Date(s.started_at).getTime()) / 1000) : 0;
  const remaining = s.expires_at && active ? Math.max(0, Math.round((new Date(s.expires_at).getTime() - now) / 1000)) : null;
  const fmt = (n: number) => `${Math.floor(n / 60)}:${String(n % 60).padStart(2, "0")}`;

  return (
    <>
      <div className="row between">
        <h1>Session · {device ? <Link to={`/devices/${device.id}`}>{device.name}</Link> : "…"}</h1>
        <div className="row">
          <span className={`badge ${active ? "green" : s.state === "requested" ? "amber" : "grey"}`}>{s.state}</span>
          {active && <span>⏱ {fmt(elapsed)}{remaining != null && <span className="muted"> · expires in {fmt(remaining)}</span>}</span>}
          {device && <span className={`badge ${device.online ? "green" : "red"}`}>{device.online ? "device online" : "device offline"}</span>}
          {(active || s.state === "requested") && canDrive &&
            <button className="danger" onClick={() => api.endSession(id).then(setS).catch((e) => setError(e.message))}>Disconnect</button>}
        </div>
      </div>
      {error && <div className="error">{error}</div>}
      {s.state === "requested" && <div className="card notice">Waiting for the device owner to accept the request on the phone…</div>}
      {["ended", "rejected", "expired"].includes(s.state) && <div className="card notice">Session {s.state}{s.ended_by ? ` by ${s.ended_by}` : ""}{s.reason ? `: ${s.reason}` : ""}.</div>}
      {active && (
        <>
          <p className="muted small">Granted by owner: {Object.entries(s.granted).filter(([, v]) => v).map(([k]) => k).join(", ") || "nothing"}</p>
          <div className="grid-session">
            <div className="card"><RemoteScreen sessionId={id} canInput={canDrive && !!s.granted.remote_input} canScreen={canDrive && !!s.granted.screen} /></div>
            {canDrive ? <DevicePanel sessionId={id} granted={s.granted} active={active} /> : <div className="card muted">Read-only: this session belongs to another user.</div>}
          </div>
        </>
      )}
    </>
  );
}
