import { useEffect, useRef, useState } from "react";
import { api, sha256Hex } from "../services/api";
import { live } from "../services/live";
import type { CommandRecord, Transfer } from "../services/types";
import { bytes } from "./Badges";

interface Props { sessionId: string; granted: Record<string, boolean>; active: boolean }
type Tab = "info" | "apps" | "network" | "storage" | "files";

export default function DevicePanel({ sessionId, granted, active }: Props) {
  const [tab, setTab] = useState<Tab>("info");
  const [results, setResults] = useState<Record<string, CommandRecord>>({});
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function run(command: string, args: Record<string, unknown> = {}, key = command) {
    setBusy(key); setError(null);
    try {
      const r = await api.command(sessionId, command, args);
      setResults((p) => ({ ...p, [key]: r }));
      if (r.status !== "ok") setError(`${command}: ${r.result?.error ?? r.status}`);
      return r;
    } catch (e: any) { setError(e.message); } finally { setBusy(null); }
  }

  const tabs: [Tab, string, string][] = [
    ["info", "Device info", "device_info"], ["apps", "Applications", "apps"], ["network", "Network", "device_info"],
    ["storage", "Storage", "device_info"], ["files", "Files", "files"],
  ];

  return (
    <div className="card">
      <div className="tabs">
        {tabs.map(([t, label, cap]) => (
          <button key={t} className={tab === t ? "tab on" : "tab"} onClick={() => setTab(t)} title={granted[cap] ? "" : "not granted by owner"}>
            {label}{!granted[cap] && " 🔒"}
          </button>
        ))}
      </div>
      {error && <div className="error small">{error}</div>}
      {!active && <p className="muted">Session is not active.</p>}
      {active && tab === "info" && (
        <Section cap="device_info" granted={granted}>
          <button onClick={() => run("device.info")} disabled={busy !== null}>{busy === "device.info" ? "Loading…" : "Refresh device info"}</button>
          <Result r={results["device.info"]} />
        </Section>
      )}
      {active && tab === "network" && (
        <Section cap="device_info" granted={granted}>
          <button onClick={() => run("network.diagnostics")} disabled={busy !== null}>{busy === "network.diagnostics" ? "Running…" : "Run network diagnostics"}</button>
          <Result r={results["network.diagnostics"]} />
        </Section>
      )}
      {active && tab === "storage" && (
        <Section cap="device_info" granted={granted}>
          <button onClick={() => run("storage.info")} disabled={busy !== null}>{busy === "storage.info" ? "Loading…" : "Get storage info"}</button>
          <StorageView r={results["storage.info"]} />
        </Section>
      )}
      {active && tab === "apps" && (
        <Section cap="apps" granted={granted}>
          <Apps sessionId={sessionId} run={run} busy={busy} list={results["apps.list"]} last={results["apps.launch"] ?? results["apps.info"]} />
        </Section>
      )}
      {active && tab === "files" && (
        <Section cap="files" granted={granted}><Files sessionId={sessionId} /></Section>
      )}
    </div>
  );
}

function Section({ cap, granted, children }: { cap: string; granted: Record<string, boolean>; children: React.ReactNode }) {
  if (!granted[cap]) return <p className="muted">The device owner did not grant “{cap}” for this session.</p>;
  return <div className="section">{children}</div>;
}

function Result({ r }: { r?: CommandRecord }) {
  if (!r) return null;
  return (
    <div>
      <p className="muted small">{r.status} · {new Date(r.created_at).toLocaleTimeString()}</p>
      <pre className="json">{JSON.stringify(r.result, null, 2)}</pre>
    </div>
  );
}

function StorageView({ r }: { r?: CommandRecord }) {
  if (!r) return null;
  const s = r.result?.storage ?? r.result;
  const used = s?.total_bytes ? 1 - s.free_bytes / s.total_bytes : 0;
  return (
    <div>
      {s?.total_bytes ? (
        <>
          <div className="meter"><div style={{ width: `${Math.round(used * 100)}%` }} /></div>
          <p>{bytes(s.free_bytes)} free of {bytes(s.total_bytes)} ({Math.round(used * 100)}% used)</p>
        </>
      ) : null}
      <Result r={r} />
    </div>
  );
}

function Apps({ sessionId, run, busy, list, last }: {
  sessionId: string; run: (c: string, a?: Record<string, unknown>, k?: string) => Promise<CommandRecord | undefined>;
  busy: string | null; list?: CommandRecord; last?: CommandRecord;
}) {
  const [filter, setFilter] = useState("");
  const [installMsg, setInstallMsg] = useState<string | null>(null);
  const apps: any[] = list?.result?.apps ?? [];
  const shown = apps.filter((a) => `${a.label} ${a.package}`.toLowerCase().includes(filter.toLowerCase()));

  async function install(file: File) {
    setInstallMsg("Uploading APK…");
    try {
      const t = await api.sendFile(sessionId, file);
      setInstallMsg("Waiting for the phone to download the APK…");
      const off = live.on("file.updated", async (e) => {
        if (e.transfer.id !== t.id) return;
        if (e.transfer.state === "completed") {
          off();
          const r = await run("apps.install", { transfer_id: t.id });
          setInstallMsg(r?.status === "ok" ? "Android's install confirmation is now showing on the phone — the owner must tap Install." : `Install failed: ${r?.result?.error ?? ""}`);
        } else if (e.transfer.state === "failed" || e.transfer.state === "cancelled") {
          off(); setInstallMsg(`Transfer ${e.transfer.state}: ${e.transfer.error}`);
        }
      });
    } catch (e: any) { setInstallMsg(e.message); }
  }

  return (
    <>
      <div className="row">
        <button onClick={() => run("apps.list")} disabled={busy !== null}>{busy === "apps.list" ? "Loading…" : "List launchable apps"}</button>
        <input placeholder="filter" value={filter} onChange={(e) => setFilter(e.target.value)} />
        <label className="button">Install APK…<input type="file" accept=".apk,application/vnd.android.package-archive" hidden
          onChange={(e) => e.target.files?.[0] && install(e.target.files[0])} /></label>
      </div>
      {installMsg && <p className="muted small">{installMsg}</p>}
      {last && last.status !== "ok" && <p className="error small">{last.command}: {last.result?.error}</p>}
      <table className="table">
        <thead><tr><th>App</th><th>Package</th><th>Version</th><th /></tr></thead>
        <tbody>
          {shown.map((a) => (
            <tr key={a.package}>
              <td>{a.label}{a.system ? <span className="muted small"> system</span> : null}</td>
              <td><code className="small">{a.package}</code></td>
              <td className="small">{a.version ?? ""}</td>
              <td className="nowrap">
                <button onClick={() => run("apps.launch", { package: a.package }, "apps.launch")} disabled={busy !== null}>Launch</button>
                <button onClick={() => run("apps.info", { package: a.package }, "apps.info")} disabled={busy !== null}>Settings</button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {list && apps.length === 0 && <p className="muted">No apps returned.</p>}
    </>
  );
}

function Files({ sessionId }: { sessionId: string }) {
  const [transfers, setTransfers] = useState<Transfer[]>([]);
  const [note, setNote] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    api.transfers(sessionId).then(setTransfers);
    return live.on("file.updated", (e) => {
      if (e.transfer.session_id !== sessionId) return;
      setTransfers((p) => { const i = p.findIndex((t) => t.id === e.transfer.id); if (i < 0) return [e.transfer, ...p]; const n = p.slice(); n[i] = e.transfer; return n; });
    });
  }, [sessionId]);

  async function send(f: File) {
    setMsg(`Uploading ${f.name}…`);
    try { await api.sendFile(sessionId, f); setMsg(null); } catch (e: any) { setMsg(e.message); }
  }

  async function download(t: Transfer) {
    const res = await api.download(t.id);
    const buf = await res.arrayBuffer();
    const digest = await sha256Hex(buf);
    if (digest !== t.sha256) { setMsg(`Integrity check failed for ${t.filename}`); return; }
    const url = URL.createObjectURL(new Blob([buf]));
    const a = document.createElement("a"); a.href = url; a.download = t.filename; a.click();
    URL.revokeObjectURL(url);
    setMsg(`${t.filename}: SHA-256 verified ✔`);
  }

  return (
    <>
      <div className="row">
        <button onClick={() => input.current?.click()}>Send file to phone…</button>
        <input ref={input} type="file" hidden onChange={(e) => e.target.files?.[0] && send(e.target.files[0])} />
        <input placeholder="note shown to owner (optional)" value={note} onChange={(e) => setNote(e.target.value)} maxLength={200} />
        <button onClick={() => api.requestFile(sessionId, note).catch((e) => setMsg(e.message))}>Ask owner to pick a file</button>
      </div>
      <p className="muted small">Files from the phone are always chosen by the owner in Android's file picker.</p>
      {msg && <p className="small">{msg}</p>}
      <table className="table">
        <thead><tr><th>Direction</th><th>File</th><th>Progress</th><th>State</th><th /></tr></thead>
        <tbody>
          {transfers.map((t) => (
            <tr key={t.id}>
              <td>{t.direction === "to_device" ? "→ phone" : "← phone"}</td>
              <td>{t.filename || <span className="muted">waiting for owner</span>}<div className="muted small">{t.sha256 && `sha256 ${t.sha256.slice(0, 16)}…`}</div></td>
              <td>{t.size ? <><div className="meter small"><div style={{ width: `${Math.min(100, Math.round((t.progress / t.size) * 100))}%` }} /></div>{bytes(t.progress)} / {bytes(t.size)}</> : bytes(t.progress)}</td>
              <td><span className={`badge ${t.state === "completed" ? "green" : t.state === "failed" ? "red" : t.state === "cancelled" ? "grey" : "amber"}`}>{t.state}</span>{t.error && <div className="muted small">{t.error}</div>}</td>
              <td>
                {["pending", "uploading", "ready", "transferring"].includes(t.state) && <button onClick={() => api.cancelTransfer(t.id)}>Cancel</button>}
                {t.state === "completed" && t.direction === "from_device" && <button onClick={() => download(t)}>Download</button>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}
