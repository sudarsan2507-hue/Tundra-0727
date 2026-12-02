import { useEffect, useState } from "react";
import { api } from "./api";
import { live } from "./live";
import type { Device } from "./types";

/** Device list kept fresh by `device.updated` live events. */
export function useDevices() {
  const [devices, setDevices] = useState<Device[]>([]);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.devices().then(setDevices).catch((e) => setError(e.message));
    return live.on("device.updated", (e) => setDevices((prev) => {
      const i = prev.findIndex((d) => d.id === e.device.id);
      if (i < 0) return [...prev, e.device];
      const next = prev.slice(); next[i] = e.device; return next;
    }));
  }, []);
  return { devices, error };
}
