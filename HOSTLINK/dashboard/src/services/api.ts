import type { AuditEntry, CommandRecord, Device, RemoteSession, Stats, Transfer, User } from "./types";

// Token is kept in sessionStorage (cleared when the tab closes) rather than localStorage.
const TOKEN_KEY = "hostlink.token";

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

export const auth = {
  get token(): string | null { return sessionStorage.getItem(TOKEN_KEY); },
  set(token: string | null) {
    if (token) sessionStorage.setItem(TOKEN_KEY, token); else sessionStorage.removeItem(TOKEN_KEY);
  },
};

async function request<T>(method: string, path: string, body?: unknown, raw = false): Promise<T> {
  const headers: Record<string, string> = {};
  if (auth.token) headers.Authorization = `Bearer ${auth.token}`;
  let payload: BodyInit | undefined;
  if (body instanceof FormData) payload = body;
  else if (body !== undefined) { headers["Content-Type"] = "application/json"; payload = JSON.stringify(body); }
  const res = await fetch(path, { method, headers, body: payload });
  if (res.status === 401 && path !== "/api/v1/auth/login") {
    auth.set(null);
    window.dispatchEvent(new Event("hostlink:logout"));
  }
  if (!res.ok) {
    let msg = res.statusText;
    try { const j = await res.json(); msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch { /* ignore */ }
    throw new ApiError(res.status, msg);
  }
  return (raw ? res : res.json()) as Promise<T>;
}

export const api = {
  login: (username: string, password: string) =>
    request<{ access_token: string; user: User }>("POST", "/api/v1/auth/login", { username, password }),
  me: () => request<User>("GET", "/api/v1/auth/me"),
  stats: () => request<Stats>("GET", "/api/v1/stats"),
  devices: () => request<Device[]>("GET", "/api/v1/devices"),
  device: (id: string) => request<Device>("GET", `/api/v1/devices/${id}`),
  renameDevice: (id: string, name: string) => request<Device>("PATCH", `/api/v1/devices/${id}`, { name }),
  revokeDevice: (id: string) => request<Device>("POST", `/api/v1/devices/${id}/revoke`),
  createPairing: (label: string) =>
    request<{ pairing_id: string; token: string; expires_at: string; qr_payload: string }>("POST", "/api/v1/pairing", { label }),
  sessions: (q: { device_id?: string; state?: string } = {}) => {
    const p = new URLSearchParams(Object.entries(q).filter(([, v]) => v) as [string, string][]);
    return request<RemoteSession[]>("GET", `/api/v1/sessions?${p}`);
  },
  session: (id: string) => request<RemoteSession>("GET", `/api/v1/sessions/${id}`),
  startSession: (device_id: string) => request<RemoteSession>("POST", "/api/v1/sessions", { device_id }),
  endSession: (id: string) => request<RemoteSession>("POST", `/api/v1/sessions/${id}/end`),
  command: (sid: string, command: string, args: Record<string, unknown> = {}) =>
    request<CommandRecord>("POST", `/api/v1/sessions/${sid}/commands`, { command, args }),
  commands: (sid: string) => request<CommandRecord[]>("GET", `/api/v1/sessions/${sid}/commands`),
  sendFile: (sid: string, file: File) => {
    const fd = new FormData(); fd.append("file", file);
    return request<Transfer>("POST", `/api/v1/sessions/${sid}/files/to-device`, fd);
  },
  requestFile: (sid: string, note: string) => {
    const fd = new FormData(); fd.append("note", note);
    return request<Transfer>("POST", `/api/v1/sessions/${sid}/files/from-device`, fd);
  },
  transfers: (sid: string) => request<Transfer[]>("GET", `/api/v1/sessions/${sid}/files`),
  cancelTransfer: (id: string) => request<Transfer>("POST", `/api/v1/files/${id}/cancel`),
  download: (id: string) => request<Response>("GET", `/api/v1/files/${id}/download`, undefined, true),
  audit: (q: { device_id?: string; session_id?: string; limit?: number } = {}) => {
    const p = new URLSearchParams(Object.entries(q).filter(([, v]) => v !== undefined).map(([k, v]) => [k, String(v)]));
    return request<AuditEntry[]>("GET", `/api/v1/audit?${p}`);
  },
  users: () => request<(User & { active: boolean })[]>("GET", "/api/v1/users"),
  createUser: (username: string, password: string, role: string) =>
    request<User>("POST", "/api/v1/users", { username, password, role }),
  updateUser: (id: string, patch: { role?: string; active?: boolean }) => request<User>("PATCH", `/api/v1/users/${id}`, patch),
};

export async function sha256Hex(buf: ArrayBuffer): Promise<string> {
  const d = await crypto.subtle.digest("SHA-256", buf);
  return Array.from(new Uint8Array(d)).map((b) => b.toString(16).padStart(2, "0")).join("");
}
