import { Link } from "react-router-dom";
import { ago, Battery, OnlineBadge } from "../components/Badges";
import { useDevices } from "../services/useDevices";
import { useAuth } from "../App";

export default function DevicesPage() {
  const { devices, error } = useDevices();
  const { user } = useAuth();
  return (
    <>
      <div className="row between"><h1>Devices</h1>{user?.role === "admin" && <Link className="button primary" to="/pair">+ Pair device</Link>}</div>
      {error && <div className="error">{error}</div>}
      <div className="card">
        <table className="table">
          <thead><tr><th>Name</th><th>Model</th><th>Android</th><th>Status</th><th>Battery</th><th>Last connection</th><th>Pairing</th></tr></thead>
          <tbody>
            {devices.map((d) => (
              <tr key={d.id}>
                <td><Link to={`/devices/${d.id}`}>{d.name}</Link></td>
                <td>{[d.manufacturer, d.model].filter(Boolean).join(" ") || "–"}</td>
                <td>{d.android_version || "–"}{d.sdk_int ? <span className="muted"> (API {d.sdk_int})</span> : null}</td>
                <td><OnlineBadge d={d} /></td>
                <td><Battery d={d} /></td>
                <td>{d.online ? "now" : ago(d.last_seen)}</td>
                <td>{d.status === "paired" ? <span className="badge blue">paired</span> : <span className="badge red">revoked</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {devices.length === 0 && <p className="muted">No devices yet.</p>}
      </div>
    </>
  );
}
