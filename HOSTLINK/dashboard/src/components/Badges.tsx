import type { Device } from "../services/types";

export function OnlineBadge({ d }: { d: Device }) {
  if (d.status === "revoked") return <span className="badge red">revoked</span>;
  return d.online ? <span className="badge green">online</span> : <span className="badge grey">offline</span>;
}

export function Battery({ d }: { d: Pick<Device, "battery_percent" | "charging"> }) {
  if (d.battery_percent == null) return <span className="muted">–</span>;
  const cls = d.battery_percent < 20 ? "red" : d.battery_percent < 50 ? "amber" : "green";
  return <span className={`badge ${cls}`}>{d.battery_percent}%{d.charging ? " ⚡" : ""}</span>;
}

export function ago(iso: string | null): string {
  if (!iso) return "never";
  const s = Math.round((Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return `${s}s ago`;
  if (s < 3600) return `${Math.round(s / 60)}m ago`;
  if (s < 86400) return `${Math.round(s / 3600)}h ago`;
  return new Date(iso).toLocaleString();
}

export function bytes(n?: number | null): string {
  if (n == null) return "–";
  const u = ["B", "KB", "MB", "GB", "TB"];
  let i = 0; let v = n;
  while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; }
  return `${v.toFixed(v < 10 && i ? 1 : 0)} ${u[i]}`;
}
