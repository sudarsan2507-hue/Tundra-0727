// Live dashboard channel (/ws/dashboard) with automatic reconnection.
import { auth } from "./api";

type Listener = (event: any) => void;

class LiveChannel {
  private ws: WebSocket | null = null;
  private listeners = new Map<string, Set<Listener>>();
  private joined = new Set<string>();
  private retry = 0;
  private timer: number | undefined;
  private pingTimer: number | undefined;
  private wanted = false;
  connected = false;

  start() {
    this.wanted = true;
    if (!this.ws) this.open();
  }

  stop() {
    this.wanted = false;
    window.clearTimeout(this.timer);
    this.ws?.close();
    this.ws = null;
  }

  private open() {
    const token = auth.token;
    if (!token) return;
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws/dashboard`);
    this.ws = ws;
    ws.onopen = () => ws.send(JSON.stringify({ type: "auth", token }));
    ws.onmessage = (m) => {
      const ev = JSON.parse(m.data);
      if (ev.type === "hello") {
        this.connected = true;
        this.retry = 0;
        this.joined.forEach((sid) => this.send({ type: "session.join", session_id: sid }));
        this.pingTimer = window.setInterval(() => this.send({ type: "ping" }), 20000);
      }
      this.emit(ev.type, ev);
      this.emit("*", ev);
    };
    ws.onclose = () => {
      this.connected = false;
      window.clearInterval(this.pingTimer);
      this.emit("connection", { type: "connection", connected: false });
      this.ws = null;
      if (this.wanted) {
        const delay = Math.min(30000, 1000 * 2 ** this.retry++);
        this.timer = window.setTimeout(() => this.open(), delay);
      }
    };
  }

  send(msg: object): boolean {
    if (this.ws?.readyState === WebSocket.OPEN) { this.ws.send(JSON.stringify(msg)); return true; }
    return false;
  }

  join(sessionId: string) { this.joined.add(sessionId); this.send({ type: "session.join", session_id: sessionId }); }
  leave(sessionId: string) { this.joined.delete(sessionId); this.send({ type: "session.leave", session_id: sessionId }); }

  on(type: string, fn: Listener): () => void {
    if (!this.listeners.has(type)) this.listeners.set(type, new Set());
    this.listeners.get(type)!.add(fn);
    return () => this.listeners.get(type)?.delete(fn);
  }

  private emit(type: string, ev: any) { this.listeners.get(type)?.forEach((fn) => fn(ev)); }
}

export const live = new LiveChannel();
