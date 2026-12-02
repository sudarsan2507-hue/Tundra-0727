import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useAuth } from "../App";
import { ago, Battery, bytes, OnlineBadge } from "../components/Badges";
import { api } from "../services/api";
import { live } from "../services/live";
import type { Device, RemoteSession } from "../services/types";
import AuditPage from "./AuditPage";

export default function DeviceDetailPage() {
  const { id = "" } = useParams();
  const nav = useNavigate();
  const { user } = useAuth();
  const [d, setD] = useState<Device | null>(null);
  const [sessions, setSessions] = useState<RemoteSession[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const load = () => { api.device(id).then(setD).catch((e) => setError(e.message)); api.sessions({ device_id: id }).then(setSessions); };
    load();
    const a = live.on("device.updated", (e) => { if (e.device.id === id) setD((p) => ({ ...p, ...e.device })); });
    const b = live.on("session.updated", (e) => { if (e.session.device_id === id) load(); });
    return () => { a(); b(); };
  }, [id]);

  async function start() {
    setBusy(true); setError(null);
    try { const s = await api.startSession(id); nav(`/sessions/${s.id}`); }
    catch (e: any) { setError(e.message); } finally { setBusy(false); }
  }

  async function revoke() {
    if (!confirm(`Revoke ${d?.name}? It will be disconnected and must be paired again.`)) return;
    try { setD(await api.revokeDevice(id)); } catch (e: any) { setError(e.message); }
  }

  async function rename() {
    const name = prompt("Device name", d?.name);
    if (name) try { setD(await api.renameDevice(id, name)); } catch (e: any) { setError(e.message); }
  }

  if (!d) return error ? <div className="error">{error}</div> : <div className="muted">Loading…</div>;
  const open = sessions.find((s) => s.state === "active" || s.state === "requested");
  const canControl = user?.role !== "viewer";
  const net = (d.network ?? {}) as Record<string, any>;
  return (
    <>
      <div className="row between">
        <h1>{d.name} <OnlineBadge d={d} /></h1>
        <div className="row">
          {open ? <Link className="button primary" to={`/sessions/${open.id}`}>Open {open.state} session</Link>
            : canControl && <button className="primary" disabled={!d.online || d.status !== "paired" || busy} onClick={start}>Start remote session</button>}
          {user?.role === "admin" && <button onClick={rename}>Rename</button>}
          {user?.role === "admin" && d.status === "paired" && <button className="danger" onClick={revoke}>Revoke</button>}
        </div>
      </div>
      {error && <div className="error">{error}</div>}
      <div className="grid2">
        <div className="card">
          <h2>Device</h2>
          <dl className="kv">
            <dt>Model</dt><dd>{[d.manufacturer, d.model].filter(Boolean).join(" ") || "–"}</dd>
            <dt>Android</dt><dd>{d.android_version || "–"} {d.sdk_int ? `(API ${d.sdk_int})` : ""}</dd>
            <dt>Client app</dt><dd>{d.app_version || "–"}</dd>
            <dt>Battery</dt><dd><Battery d={d} /></dd>
            <dt>Network</dt><dd>{net.type ? `${net.type}${net.validated ? " (internet ok)" : ""}${net.metered ? " · metered" : ""}` : "–"}</dd>
            <dt>Storage</dt><dd>{d.storage ? `${bytes(d.storage.free_bytes)} free of ${bytes(d.storage.total_bytes)}` : "–"}</dd>
            <dt>Last connection</dt><dd>{d.online ? "connected now" : ago(d.last_seen)} {d.last_ip && <span className="muted">from {d.last_ip}</span>}</dd>
            <dt>Paired</dt><dd>{new Date(d.created_at).toLocaleString()}</dd>
            <dt>Pairing status</dt><dd>{d.status}{d.revoked_at ? ` (${new Date(d.revoked_at).toLocaleString()})` : ""}</dd>
          </dl>
          <h3>Owner-enabled capabilities</h3>
          <div className="chips">
            {Object.entries(d.capabilities || {}).map(([k, v]) => <span key={k} className={`badge ${v ? "green" : "grey"}`}>{k}</span>)}
            {Object.keys(d.capabilities || {}).length === 0 && <span className="muted">reported when the device connects</span>}
          </div>
          {!d.online && d.status === "paired" && <p className="muted small">The device must be online, and its owner must accept on the phone, before a session can start.</p>}
        </div>
        <div className="card">
          <h2>Session history</h2>
          <table className="table">
            <thead><tr><th>Requested</th><th>State</th><th>Duration</th><th>Ended by</th></tr></thead>
            <tbody>
              {sessions.map((s) => (
                <tr key={s.id}>
                  <td><Link to={`/sessions/${s.id}`}>{new Date(s.requested_at).toLocaleString()}</Link></td>
                  <td><span className={`badge ${s.state === "active" ? "green" : s.state === "requested" ? "amber" : "grey"}`}>{s.state}</span></td>
                  <td>{s.started_at ? dur(s.started_at, s.ended_at) : "–"}</td>
                  <td>{s.ended_by ?? "–"} {s.reason && <span className="muted small">({s.reason})</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
      <div className="card"><h2>Audit trail</h2><AuditPage deviceId={id} /></div>
    </>
  );
}

function dur(a: string, b: string | null) {
  const s = Math.round(((b ? new Date(b).getTime() : Date.now()) - new Date(a).getTime()) / 1000);
  return `${Math.floor(s / 60)}m ${s % 60}s`;
}
