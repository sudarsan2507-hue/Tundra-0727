export type Role = "admin" | "operator" | "viewer";

export interface User { id: string; username: string; role: Role }

export interface Device {
  id: string; name: string; model: string; manufacturer: string; android_version: string; sdk_int: number;
  app_version: string; status: "paired" | "revoked"; online: boolean; last_seen: string | null; last_ip: string | null;
  battery_percent: number | null; charging: boolean | null; network: Record<string, unknown> | null;
  storage: Record<string, number> | null; capabilities: Record<string, boolean>; created_at: string;
  revoked_at: string | null; open_session_id?: string | null;
}

export type SessionState = "requested" | "active" | "ended" | "rejected" | "expired";

export interface RemoteSession {
  id: string; device_id: string; user_id: string; state: SessionState; reason: string; requested_at: string;
  started_at: string | null; ended_at: string | null; expires_at: string | null; ended_by: string | null;
  granted: Record<string, boolean>;
}

export interface CommandRecord {
  id: string; session_id: string; command: string; args: Record<string, unknown>;
  status: "pending" | "ok" | "error" | "timeout"; result: any; created_at: string;
}

export interface Transfer {
  id: string; session_id: string; direction: "to_device" | "from_device"; filename: string; size: number;
  sha256: string; state: string; progress: number; error: string; created_at: string;
}

export interface AuditEntry {
  id: number; ts: string; actor_type: string; actor_id: string; action: string; device_id: string | null;
  session_id: string | null; ip: string | null; detail: Record<string, unknown>;
}

export interface Stats {
  registered: number; online: number; offline: number; active_sessions: number; recent_activity: AuditEntry[];
}
