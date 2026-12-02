import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In development the backend runs on :8000; Vite proxies API and WebSocket calls to it
// so the dashboard can use same-origin relative URLs (as in production behind Caddy).
const backend = process.env.HOSTLINK_BACKEND ?? "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": backend,
      "/healthz": backend,
      "/ws": { target: backend.replace(/^http/, "ws"), ws: true },
    },
  },
  test: { environment: "node" },
} as any);
