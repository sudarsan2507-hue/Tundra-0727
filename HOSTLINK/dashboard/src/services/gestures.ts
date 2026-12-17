// Converts pointer events on the remote-screen element into HLP REMOTE_INPUT payloads.
export interface Pt { x: number; y: number; t: number }
export type Mod = "ctrl" | "shift"; // laptops: held during a click (pick several tabs or files)

export type RemoteInput =
  | { action: "tap" | "long_press"; x: number; y: number; mods?: Mod[] }
  | { action: "swipe"; x: number; y: number; x2: number; y2: number; duration_ms: number; drag?: boolean; mods?: Mod[] }
  | { action: "scroll"; x: number; y: number; direction: "up" | "down" | "left" | "right" }
  | { action: "key"; key: string }
  | { action: "text"; text: string };

const clamp = (v: number) => Math.min(1, Math.max(0, v));

/** Map a client (page) coordinate to normalised [0,1] video coordinates, honouring object-fit: contain. */
export function toVideoCoords(clientX: number, clientY: number, rect: { left: number; top: number; width: number; height: number },
  videoW: number, videoH: number): { x: number; y: number } | null {
  if (!videoW || !videoH) return null;
  const scale = Math.min(rect.width / videoW, rect.height / videoH);
  const w = videoW * scale, h = videoH * scale;
  const ox = rect.left + (rect.width - w) / 2, oy = rect.top + (rect.height - h) / 2;
  const x = (clientX - ox) / w, y = (clientY - oy) / h;
  if (x < 0 || x > 1 || y < 0 || y > 1) return null;
  return { x: +x.toFixed(4), y: +y.toFixed(4) };
}

/** Classify a pointer down/up pair as tap, long press or swipe. */
export function classify(down: Pt, up: Pt): RemoteInput {
  const dist = Math.hypot(up.x - down.x, up.y - down.y);
  const dt = Math.max(1, up.t - down.t);
  if (dist < 0.02) {
    return dt >= 550 ? { action: "long_press", x: down.x, y: down.y } : { action: "tap", x: down.x, y: down.y };
  }
  return { action: "swipe", x: clamp(down.x), y: clamp(down.y), x2: clamp(up.x), y2: clamp(up.y), duration_ms: Math.min(5000, Math.max(50, Math.round(dt))) };
}

export function wheelToScroll(deltaX: number, deltaY: number, at: { x: number; y: number }): RemoteInput {
  const direction = Math.abs(deltaY) >= Math.abs(deltaX) ? (deltaY > 0 ? "down" : "up") : (deltaX > 0 ? "right" : "left");
  return { action: "scroll", x: at.x, y: at.y, direction };
}
