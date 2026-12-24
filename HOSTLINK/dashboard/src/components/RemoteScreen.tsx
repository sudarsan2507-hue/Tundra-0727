import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { classify, toVideoCoords, wheelToScroll, type Mod, type Pt, type RemoteInput } from "../services/gestures";
import { live } from "../services/live";
import { ScreenViewer, type StreamStats } from "../services/webrtc";

interface Props {
  sessionId: string; canInput: boolean; canScreen: boolean; onAspect?: (aspect: number) => void; desktop?: boolean;
  appMode?: boolean; // inside the HOSTLINK phone app: start the picture and the full view by itself
}

// Extra keys for laptops / PCs (HOSTLINK for laptop), in the "⌨" menu.
const PC_KEYS: [string, string][] = [
  ["copy", "Copy"], ["paste", "Paste"], ["cut", "Cut"], ["select_all", "Select all"], ["undo", "Undo"], ["redo", "Redo"],
  ["tab", "Tab"], ["delete", "Delete"], ["arrow_up", "↑"], ["arrow_down", "↓"], ["arrow_left", "←"], ["arrow_right", "→"],
  ["page_up", "Page up"], ["page_down", "Page down"], ["task_view", "All windows"], ["close_window", "Close window"],
  ["task_manager", "Task manager"],
];

export default function RemoteScreen({ sessionId, canInput, canScreen, onAspect, desktop, appMode }: Props) {
  const video = useRef<HTMLVideoElement>(null);
  const stage = useRef<HTMLDivElement>(null);
  const viewer = useRef<ScreenViewer | null>(null);
  const down = useRef<Pt | null>(null);
  const iceServers = useRef<RTCIceServer[]>([]);
  const relayRef = useRef(false);
  const [relay, setRelay] = useState(false);
  const [state, setState] = useState<string>("idle");
  const [stats, setStats] = useState<StreamStats | null>(null);
  const [text, setText] = useState("");
  // A phone screen (phone-to-phone) does not need 1080p: a smaller picture travels faster.
  const small = typeof window !== "undefined" && window.innerWidth < 700;
  const [opts, setOpts] = useState(small ? { max_width: 720, max_fps: 30, max_kbps: 1500 } : { max_width: 1080, max_fps: 30, max_kbps: 3000 });
  const [showStats, setShowStats] = useState(false);
  const [dragMode, setDragMode] = useState(false); // laptops: finger drag = scroll (off) or hold-and-drag (on)
  const mouseRef = useRef(false);
  // laptops: Ctrl / Shift stay held for every click until tapped off (pick several tabs, files, lines)
  const [mods, setMods] = useState<Mod[]>([]);
  const modsRef = useRef<Mod[]>([]);
  const evMods = useRef<Mod[]>([]);
  const toggleMod = (m: Mod) => setMods((cur) => (cur.includes(m) ? cur.filter((x) => x !== m) : [...cur, m]));
  // zoom: pinch with two fingers (or ctrl + wheel, or the + / − buttons); move with two fingers
  const [zoom, setZoom] = useState({ s: 1, x: 0, y: 0 });
  const zoomRef = useRef(zoom); zoomRef.current = zoom;
  const touches = useRef(new Map<number, { x: number; y: number }>());
  const pinch = useRef<{ d: number; mx: number; my: number; z: { s: number; x: number; y: number } } | null>(null);
  const pinched = useRef(false);
  // focus mode: only the remote screen and its buttons, filling the whole window (auto for a laptop on a phone)
  const [focus, setFocus] = useState(false);
  const autoFocused = useRef(false);
  const usedFullscreen = useRef(false);
  const [aspect, setAspect] = useState(9 / 19.5);
  const [note, setNote] = useState<string | null>(null);

  modsRef.current = mods;
  const send = (data: RemoteInput) => {
    if (!canInput) return;
    if (desktop && (data.action === "tap" || data.action === "long_press" || data.action === "swipe")) {
      const m = [...new Set([...modsRef.current, ...evMods.current])];
      if (m.length) data = { ...data, mods: m };
    }
    live.send({ type: "input", session_id: sessionId, data });
  };

  useEffect(() => {
    const offSignal = live.on("signal", async (e) => {
      if (e.session_id !== sessionId) return;
      if (!viewer.current) return;
      await viewer.current.handleSignal(e.data);
    });
    const makeViewer = () => {
      viewer.current?.close();
      viewer.current = new ScreenViewer(sessionId, iceServers.current, (s) => {
        if (video.current) { video.current.srcObject = s; video.current.play().catch(() => undefined); }
      }, (st) => setState(st), relayRef.current);
    };
    const offReq = live.on("stream.requested", (e) => {
      if (e.session_id !== sessionId) return;
      if (!e.ok) { setState("device offline"); return; }
      iceServers.current = e.ice_servers;
      makeViewer();
      setState("waiting for the device to start capturing");
    });
    const offState = live.on("stream.state", (e) => {
      if (e.session_id !== sessionId) return;
      if (e.active) {
        if (!viewer.current) makeViewer();
        setState("device is capturing; connecting…");
      } else if (e.info?.pending) {
        setState(e.info.reason ?? "waiting for owner consent on the phone"); // keep the viewer: consent may follow
      } else {
        setState(`stopped${e.info?.reason ? `: ${e.info.reason}` : ""}`); viewer.current?.close(); viewer.current = null; setStats(null);
      }
    });
    const offErr = live.on("error", (e) => { if (!e.session_id || e.session_id === sessionId) setNote(e.message); });
    const t = window.setInterval(async () => { if (viewer.current) setStats(await viewer.current.stats()); }, 1000);
    return () => {
      offSignal(); offReq(); offState(); offErr(); window.clearInterval(t);
      viewer.current?.close(); viewer.current = null;
      live.send({ type: "stream.stop", session_id: sessionId });
    };
  }, [sessionId]);

  const startStream = () => { setNote(null); live.send({ type: "stream.start", session_id: sessionId, data: opts }); };
  const stopStream = () => { live.send({ type: "stream.stop", session_id: sessionId }); viewer.current?.close(); viewer.current = null; setState("stopped"); setStats(null); };

  const screenBox = () => video.current!.parentElement!.getBoundingClientRect();
  const clampZoom = (z: { s: number; x: number; y: number }) => {
    const r = screenBox(), sc = Math.min(5, Math.max(1, z.s));
    return { s: sc, x: Math.min(0, Math.max(r.width - r.width * sc, z.x)), y: Math.min(0, Math.max(r.height - r.height * sc, z.y)) };
  };
  const zoomAt = (f: number, cx?: number, cy?: number) => {
    const r = screenBox(), z = zoomRef.current;
    const px = cx ?? r.width / 2, py = cy ?? r.height / 2;
    const ux = (px - z.x) / z.s, uy = (py - z.y) / z.s, ns = z.s * f;
    setZoom(clampZoom({ s: ns, x: px - ux * ns, y: py - uy * ns }));
  };
  const local = (e: { clientX: number; clientY: number }) => { const r = screenBox(); return { x: e.clientX - r.left, y: e.clientY - r.top }; };
  const pinchState = () => {
    const [a, b] = [...touches.current.values()];
    return { d: Math.hypot(a.x - b.x, a.y - b.y) || 1, mx: (a.x + b.x) / 2, my: (a.y + b.y) / 2 };
  };
  const onMove = (e: PointerEvent) => {
    if (!touches.current.has(e.pointerId)) return;
    touches.current.set(e.pointerId, local(e));
    const p0 = pinch.current;
    if (!p0 || touches.current.size < 2) return;
    const now = pinchState(), z = p0.z;
    const ns = z.s * now.d / p0.d;
    const ux = (p0.mx - z.x) / z.s, uy = (p0.my - z.y) / z.s; // the remote point that was under the fingers stays under them
    setZoom(clampZoom({ s: ns, x: now.mx - ux * ns, y: now.my - uy * ns }));
  };

  function point(e: { clientX: number; clientY: number }) {
    const v = video.current;
    if (!v) return null;
    return toVideoCoords(e.clientX, e.clientY, v.getBoundingClientRect(), v.videoWidth, v.videoHeight);
  }
  const onDown = (e: PointerEvent) => {
    touches.current.set(e.pointerId, local(e));
    if (touches.current.size === 2) { // second finger: this is a zoom/move, not a tap
      down.current = null; pinched.current = true;
      pinch.current = { ...pinchState(), z: zoomRef.current };
      (e.target as HTMLElement).setPointerCapture(e.pointerId);
      return;
    }
    if (touches.current.size > 2) return;
    pinched.current = false;
    const p = point(e); if (!p) return;
    (e.target as HTMLElement).setPointerCapture(e.pointerId);
    mouseRef.current = e.pointerType === "mouse";
    evMods.current = [...(e.ctrlKey || e.metaKey ? ["ctrl" as Mod] : []), ...(e.shiftKey ? ["shift" as Mod] : [])]; // a real ctrl/shift + click
    down.current = { ...p, t: performance.now() };
  };
  const onUp = (e: PointerEvent) => {
    touches.current.delete(e.pointerId);
    if (pinched.current) { // end of a zoom: send nothing to the device
      pinch.current = null;
      if (touches.current.size === 0) pinched.current = false;
      down.current = null;
      return;
    }
    const start = down.current; down.current = null;
    if (!start) return;
    const v = video.current!;
    const r = v.getBoundingClientRect();
    // allow swipes that end outside the picture: clamp instead of dropping
    const p = point(e) ?? toVideoCoords(Math.min(Math.max(e.clientX, r.left), r.right), Math.min(Math.max(e.clientY, r.top), r.bottom), r, v.videoWidth, v.videoHeight);
    if (!p) return;
    const g = classify(start, { ...p, t: performance.now() });
    // On a laptop a real mouse always drags; a finger scrolls unless drag mode is on.
    if (desktop && g.action === "swipe" && (dragMode || mouseRef.current)) g.drag = true;
    send(g);
  };
  // Native, non-passive listener: React's onWheel is passive, so it cannot stop the page from scrolling.
  const sendRef = useRef(send);
  sendRef.current = send;
  const zoomAtRef = useRef(zoomAt);
  zoomAtRef.current = zoomAt;
  useEffect(() => {
    const v = video.current;
    if (!v) return;
    let last = 0;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      if (e.ctrlKey) { const r = v.parentElement!.getBoundingClientRect(); zoomAtRef.current(e.deltaY < 0 ? 1.25 : 0.8, e.clientX - r.left, e.clientY - r.top); return; }
      const now = performance.now();
      if (now - last < 250) return; // one phone scroll per wheel "flick"
      last = now;
      const p = toVideoCoords(e.clientX, e.clientY, v.getBoundingClientRect(), v.videoWidth, v.videoHeight);
      if (p) sendRef.current(wheelToScroll(e.deltaX, e.deltaY, p));
    };
    v.addEventListener("wheel", onWheel, { passive: false });
    return () => v.removeEventListener("wheel", onWheel);
  }, []);
  const PC_KEY: Record<string, string> = { Escape: "escape", Tab: "tab", Delete: "delete", ArrowUp: "arrow_up", ArrowDown: "arrow_down",
    ArrowLeft: "arrow_left", ArrowRight: "arrow_right", PageUp: "page_up", PageDown: "page_down", " ": "space" };
  const PC_CTRL: Record<string, string> = { c: "copy", v: "paste", x: "cut", a: "select_all", z: "undo", y: "redo" };
  const onKey = (e: KeyboardEvent) => {
    if (desktop) {
      const k = (e.ctrlKey || e.metaKey) ? PC_CTRL[e.key.toLowerCase()] : PC_KEY[e.key];
      if (k) { send({ action: "key", key: k }); e.preventDefault(); return; }
    }
    if (e.key === "Backspace") { send({ action: "key", key: "backspace" }); e.preventDefault(); }
    else if (e.key === "Enter") { send({ action: "key", key: "enter" }); e.preventDefault(); }
    else if (e.key === "Escape") { send({ action: "key", key: "back" }); e.preventDefault(); }
    else if (e.key.length === 1 && !e.ctrlKey && !e.metaKey) { send({ action: "text", text: e.key }); e.preventDefault(); }
  };

  const streaming = !!viewer.current;
  const playing = !!stats;
  const sideways = aspect > 1;
  const phoneSized = typeof window !== "undefined" && Math.min(window.innerWidth, window.innerHeight) < 600;
  // in the app: start the picture by itself
  const autoStarted = useRef(false);
  useEffect(() => {
    if (!appMode || !canScreen || autoStarted.current) return;
    let t = 0;
    const go = () => { window.clearTimeout(t); t = window.setTimeout(() => { if (!autoStarted.current) { autoStarted.current = true; startStream(); } }, 300); };
    const off = live.on("hello", go);
    if (live.connected) go();
    return () => { off(); window.clearTimeout(t); };
  }, [appMode, canScreen]);
  // a laptop on a phone (or anything in the app): go straight to the full view once the picture arrives
  useEffect(() => {
    if ((appMode || (desktop && phoneSized)) && playing && !autoFocused.current) { autoFocused.current = true; setFocus(true); }
    if (!playing) autoFocused.current = false;
  }, [desktop, phoneSized, playing, appMode]);
  // inside the HOSTLINK app: turn the phone sideways and hide the phone's bars in the full view
  useEffect(() => {
    const bridge = (window as unknown as { HostLinkApp?: { setLandscape?: (on: boolean) => void; setImmersive?: (on: boolean) => void } }).HostLinkApp;
    bridge?.setLandscape?.(focus && sideways);
    bridge?.setImmersive?.(focus);
    return () => { bridge?.setLandscape?.(false); bridge?.setImmersive?.(false); };
  }, [focus, sideways]);
  useEffect(() => {
    const onFs = () => { if (!document.fullscreenElement && usedFullscreen.current) { usedFullscreen.current = false; setFocus(false); } };
    document.addEventListener("fullscreenchange", onFs);
    return () => document.removeEventListener("fullscreenchange", onFs);
  }, []);
  useEffect(() => { setZoom({ s: 1, x: 0, y: 0 }); }, [focus, aspect]);
  const toggleFocus = () => {
    if (focus) {
      setFocus(false);
      if (document.fullscreenElement) document.exitFullscreen().catch(() => undefined);
      return;
    }
    setFocus(true);
    // browsers: real full screen too, and sideways for a landscape screen (ignored where not allowed)
    stage.current?.requestFullscreen?.().then(() => {
      usedFullscreen.current = true;
      const o = screen.orientation as ScreenOrientation & { lock?: (o: string) => Promise<void> };
      if (sideways) o?.lock?.("landscape").catch(() => undefined);
    }).catch(() => undefined);
  };
  const typeText = () => { const t = window.prompt(desktop ? "Type on the laptop" : "Type on the phone"); if (t) send({ action: "text", text: t.slice(0, 1000) }); };
  const K = ({ icon, label, title, onClick, disabled, on }: { icon: string; label: string; title?: string; onClick: () => void; disabled?: boolean; on?: boolean }) => (
    <button type="button" className={`k${on ? " on" : ""}`} disabled={disabled} title={title ?? label} onClick={onClick}>
      <span className="ki">{icon}</span><span className="kl">{label}</span>
    </button>
  );
  const dot = stats ? (stats.quality === "good" ? "green" : stats.quality === "fair" ? "amber" : stats.quality === "poor" ? "red" : "grey") : "grey";
  const statsTitle = stats ? `${stats.width}×${stats.height} · ${stats.fps} fps · ${stats.kbps} kbps · RTT ${stats.rttMs ?? "–"} ms · ${stats.route}` : "";
  return (
    <div className="remote">
      <div className="remote-bar">
        {!streaming
          ? <button className="primary" disabled={!canScreen} onClick={startStream}>Start screen view</button>
          : <button onClick={stopStream}>Stop screen view</button>}
        {stats && <span className={`qdot ${dot}`} title={statsTitle} role="button" tabIndex={0}
          onClick={() => setShowStats(!showStats)}
          onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setShowStats(!showStats); } }} />}
        {stats && showStats && <span className="qtext">{statsTitle}</span>}
        <details className="settings">
          <summary title="Video settings">⚙</summary>
          <div className="settings-pop">
            <label className="inline">Max width
              <select value={opts.max_width} onChange={(e) => setOpts({ ...opts, max_width: +e.target.value })}>
                {[480, 720, 1080].map((w) => <option key={w}>{w}</option>)}
              </select></label>
            <label className="inline">FPS
              <select value={opts.max_fps} onChange={(e) => setOpts({ ...opts, max_fps: +e.target.value })}>
                {[5, 10, 15, 24, 30].map((w) => <option key={w}>{w}</option>)}
              </select></label>
            <label className="inline">kbps
              <select value={opts.max_kbps} onChange={(e) => setOpts({ ...opts, max_kbps: +e.target.value })}>
                {[300, 800, 1500, 3000, 5000].map((w) => <option key={w}>{w}</option>)}
              </select></label>
            <label className="inline" title="Use only the TURN relay (diagnostics)">
              <input type="checkbox" checked={relay} onChange={(e) => { relayRef.current = e.target.checked; setRelay(e.target.checked); }} /> Force TURN relay</label>
            <span className="muted small">Applies the next time you start the screen view.</span>
          </div>
        </details>
        {!stats && state !== "idle" && <span className="muted small">{state}</span>}
      </div>
      {!canScreen && <p className="muted">The device owner did not grant screen sharing for this session.</p>}
      <div className={`stage${focus ? " focus" : ""}${sideways ? " wide" : ""}`} ref={stage}>
        <div className="screen" tabIndex={0} onKeyDown={onKey} style={{ aspectRatio: String(aspect), ["--ar" as string]: aspect } as React.CSSProperties}
          title={!canInput ? "view only" : desktop ? "Click = click, hold or right-click = right click, drag = drag, wheel = scroll, type to send keys" : "Click = tap, drag = swipe, hold = long press, wheel = scroll, type to send keys"}>
          <video ref={video} muted playsInline autoPlay
            onPointerDown={onDown} onPointerUp={onUp} onPointerMove={onMove}
            onPointerCancel={(e) => { touches.current.delete(e.pointerId); pinch.current = null; down.current = null; if (!touches.current.size) pinched.current = false; }}
            style={{ transform: `translate(${zoom.x}px, ${zoom.y}px) scale(${zoom.s})`, transformOrigin: "0 0" }} onContextMenu={(e) => {
              e.preventDefault();
              if (desktop) { const p = point(e); if (p) send({ action: "long_press", ...p }); } // right click
            }}
            onResize={(e) => { const v = e.currentTarget; if (v.videoWidth && v.videoHeight) { const a = v.videoWidth / v.videoHeight; setAspect(a); onAspect?.(a); } }}
            className={canInput ? "interactive" : ""} />
        </div>
        <div className="side-keys">
          {desktop ? <>
            <K icon="⇄" label="Switch" title="Switch window (Alt+Tab). Tap again quickly to go further back" disabled={!canInput} onClick={() => send({ action: "key", key: "alt_tab" })} />
            <K icon="⊞" label="Start" title="Start menu (Windows key)" disabled={!canInput} onClick={() => send({ action: "key", key: "win" })} />
            <K icon="▭" label="Desktop" title="Show desktop" disabled={!canInput} onClick={() => send({ action: "key", key: "show_desktop" })} />
            <K icon="Esc" label="Cancel" title="Esc" disabled={!canInput} onClick={() => send({ action: "key", key: "escape" })} />
            <K icon="Ctrl" label={mods.includes("ctrl") ? "Ctrl on" : "Ctrl"} on={mods.includes("ctrl")} disabled={!canInput}
              title="Hold Ctrl for every click until tapped again: tap several tabs or files to pick them all" onClick={() => toggleMod("ctrl")} />
            <K icon="⇧" label={mods.includes("shift") ? "Shift on" : "Shift"} on={mods.includes("shift")} disabled={!canInput}
              title="Hold Shift for every click until tapped again: pick everything from the first to the last tab or file" onClick={() => toggleMod("shift")} />
            <K icon={dragMode ? "✥" : "↕"} label={dragMode ? "Drag" : "Scroll"} on={dragMode} disabled={!canInput}
              title={dragMode ? "Finger drag = hold and drag (select, move windows). Tap for scrolling" : "Finger drag = scroll. Tap for hold-and-drag"}
              onClick={() => setDragMode(!dragMode)} />
            <details className="pc-keys">
              <summary title="More keys"><span className="ki">⌨</span><span className="kl">Keys</span></summary>
              <div className="pc-keys-pop">
                {PC_KEYS.map(([k, label]) => <button type="button" key={k} disabled={!canInput} onClick={() => send({ action: "key", key: k })}>{label}</button>)}
              </div>
            </details>
          </> : <>
            <K icon="◀" label="Back" disabled={!canInput} onClick={() => send({ action: "key", key: "back" })} />
            <K icon="●" label="Home" disabled={!canInput} onClick={() => send({ action: "key", key: "home" })} />
            <K icon="■" label="Apps" title="Recent apps" disabled={!canInput} onClick={() => send({ action: "key", key: "recents" })} />
            <K icon="🔔" label="Alerts" title="Notifications" disabled={!canInput} onClick={() => send({ action: "key", key: "notifications" })} />
            <K icon="☀" label="Quick" title="Quick settings (brightness, Wi-Fi…)" disabled={!canInput} onClick={() => send({ action: "key", key: "quick_settings" })} />
          </>}
          {focus && <K icon="✎" label="Type" title="Type text" disabled={!canInput} onClick={typeText} />}
          <K icon="＋" label="Zoom" title="Zoom in (or pinch with two fingers)" onClick={() => zoomAt(1.5)} />
          <K icon="－" label="Out" title="Zoom out" disabled={zoom.s <= 1} onClick={() => zoomAt(1 / 1.5)} />
          {zoom.s > 1 && <K icon="1×" label="Reset" title="Back to normal size" onClick={() => setZoom({ s: 1, x: 0, y: 0 })} />}
          <K icon={focus ? "✕" : "⛶"} label={focus ? "Exit" : "Full"} title={focus ? "Leave full view" : "Full view"} onClick={toggleFocus} />
        </div>
      </div>
      <form className="row" onSubmit={(e) => { e.preventDefault(); if (text) { send({ action: "text", text }); setText(""); } }}>
        <input className="grow" disabled={!canInput} placeholder={desktop ? "Type on the laptop (goes where the cursor is)" : "Type into the selected text box on the phone"} value={text} onChange={(e) => setText(e.target.value)} maxLength={1000} />
        <button disabled={!canInput || !text}>Send</button>
      </form>
      {note && <div className="error small">{note}</div>}
    </div>
  );
}
