import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../services/api";
import { live } from "../services/live";
import type { Stats } from "../services/types";
import { ago } from "../components/Badges";
import { AuditRows } from "./AuditPage";

export default function OverviewPage() {
  const [stats, setStats] = useState<Stats | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    const load = () => api.stats().then(setStats).catch((e) => setError(e.message));
    load();
    const t = window.setInterval(load, 15000);
    const offs = ["device.updated", "session.updated"].map((ev) => live.on(ev, load));
    return () => { window.clearInterval(t); offs.forEach((o) => o()); };
  }, []);
  if (error) return <div className="error">{error}</div>;
  if (!stats) return <div className="muted">Loading…</div>;
  return (
    <>
      <h1>Dashboard</h1>
      <div className="tiles">
        <Tile label="Registered devices" value={stats.registered} />
        <Tile label="Online" value={stats.online} tone="green" />
        <Tile label="Offline" value={stats.offline} tone="grey" />
        <Tile label="Active sessions" value={stats.active_sessions} tone="amber" />
      </div>
      <div className="card">
        <div className="row between"><h2>Recent activity</h2><Link to="/audit">Full audit log →</Link></div>
        <table className="table">
          <thead><tr><th>When</th><th>Action</th><th>Actor</th><th>Device</th><th>Detail</th></tr></thead>
          <tbody><AuditRows rows={stats.recent_activity} /></tbody>
        </table>
        {stats.recent_activity.length === 0 && <p className="muted">No activity yet. <Link to="/pair">Pair a device</Link> to get started.</p>}
        <p className="muted small">Updated {ago(new Date().toISOString())}</p>
      </div>
    </>
  );
}

function Tile({ label, value, tone }: { label: string; value: number; tone?: string }) {
  return <div className={`tile ${tone ?? ""}`}><div className="tile-v">{value}</div><div className="tile-l">{label}</div></div>;
}
