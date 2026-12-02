import { useEffect, useState } from "react";
import { api } from "../services/api";
import type { AuditEntry } from "../services/types";

export function AuditRows({ rows }: { rows: AuditEntry[] }) {
  return (
    <>
      {rows.map((a) => (
        <tr key={a.id}>
          <td className="nowrap">{new Date(a.ts).toLocaleString()}</td>
          <td><code>{a.action}</code></td>
          <td>{a.actor_type}{a.actor_id ? <span className="muted"> {a.actor_id.slice(0, 8)}</span> : null}</td>
          <td>{a.device_id ? <span className="muted">{a.device_id.slice(0, 8)}</span> : "–"}</td>
          <td className="small">{Object.keys(a.detail || {}).length ? JSON.stringify(a.detail).slice(0, 140) : ""}{a.ip ? <span className="muted"> · {a.ip}</span> : null}</td>
        </tr>
      ))}
    </>
  );
}

export default function AuditPage({ deviceId, sessionId }: { deviceId?: string; sessionId?: string }) {
  const [rows, setRows] = useState<AuditEntry[]>([]);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.audit({ device_id: deviceId, session_id: sessionId, limit: 200 }).then(setRows).catch((e) => setError(e.message));
  }, [deviceId, sessionId]);
  const embedded = !!(deviceId || sessionId);
  return (
    <>
      {!embedded && <h1>Audit log</h1>}
      {error && <div className="error">{error}</div>}
      <div className={embedded ? "" : "card"}>
        <table className="table">
          <thead><tr><th>When</th><th>Action</th><th>Actor</th><th>Device</th><th>Detail</th></tr></thead>
          <tbody><AuditRows rows={rows} /></tbody>
        </table>
      </div>
    </>
  );
}
