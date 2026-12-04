import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { classify, toVideoCoords, wheelToScroll, type Pt, type RemoteInput } from "../services/gestures";
import { live } from "../services/live";
import { ScreenViewer, type StreamStats } from "../services/webrtc";

interface Props { sessionId: string; canInput: boolean; canScreen: boolean; onAspect?: (aspect: number) => void }

export default function RemoteScreen({ sessionId, canInput, canScreen, onAspect }: Props) {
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
  const [aspect, setAspect] = useState(9 / 19.5);
  const [note, setNote] = useState<string | null>(null);

  const send = (data: RemoteInput) => {
    if (!canInput) return;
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

  function point(e: { clientX: number; clientY: number }) {
    const v = video.current;
    if (!v) return null;
    return toVideoCoords(e.clientX, e.clientY, v.getBoundingClientRect(), v.videoWidth, v.videoHeight);
  }
  const onDown = (e: PointerEvent) => {
    const p = point(e); if (!p) return;
    (e.target as HTMLElement).setPointerCapture(e.pointerId);
    down.current = { ...p, t: performance.now() };
  };
  const onUp = (e: PointerEvent) => {
    const start = down.current; down.current = null;
    if (!start) return;
    const v = video.current!;
    const r = v.getBoundingClientRect();
    // allow swipes that end outside the picture: clamp instead of dropping
    const p = point(e) ?? toVideoCoords(Math.min(Math.max(e.clientX, r.left), r.right), Math.min(Math.max(e.clientY, r.top), r.bottom), r, v.videoWidth, v.videoHeight);
    if (!p) return;
    send(classify(start, { ...p, t: performance.now() }));
  };
  // Native, non-passive listener: React's onWheel is passive, so it cannot stop the page from scrolling.
  const sendRef = useRef(send);
  sendRef.current = send;
  useEffect(() => {
    const v = video.current;
    if (!v) return;
    let last = 0;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      const now = performance.now();
      if (now - last < 250) return; // one phone scroll per wheel "flick"
      last = now;
      const p = toVideoCoords(e.clientX, e.clientY, v.getBoundingClientRect(), v.videoWidth, v.videoHeight);
      if (p) sendRef.current(wheelToScroll(e.deltaX, e.deltaY, p));
    };
    v.addEventListener("wheel", onWheel, { passive: false });
    return () => v.removeEventListener("wheel", onWheel);
  }, []);
  const onKey = (e: KeyboardEvent) => {
    if (e.key === "Backspace") { send({ action: "key", key: "backspace" }); e.preventDefault(); }
    else if (e.key === "Enter") { send({ action: "key", key: "enter" }); e.preventDefault(); }
    else if (e.key === "Escape") { send({ action: "key", key: "back" }); e.preventDefault(); }
    else if (e.key.length === 1 && !e.ctrlKey && !e.metaKey) { send({ action: "text", text: e.key }); e.preventDefault(); }
  };

  const streaming = !!viewer.current;
  const dot = stats ? (stats.quality === "good" ? "green" : stats.quality === "fair" ? "amber" : stats.quality === "poor" ? "red" : "grey") : "grey";
  const statsTitle = stats ? `${stats.width}×${stats.height} · ${stats.fps} fps · ${stats.kbps} kbps · RTT ${stats.rttMs ?? "–"} ms · ${stats.route}` : "";
  return (
    <div className="remote">
      <div className="remote-bar">
        {!streaming
          ? <button className="primary" disabled={!canScreen} onClick={startStream}>Start screen view</button>
          : <button onClick={stopStream}>Stop screen view</button>}
        {stats && <span className={`qdot ${dot}`} title={statsTitle} onClick={() => setShowStats(!showStats)} />}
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
      <div className="stage" ref={stage}>
        <div className="screen" tabIndex={0} onKeyDown={onKey} style={{ aspectRatio: String(aspect), ["--ar" as string]: aspect } as React.CSSProperties}
          title={canInput ? "Click = tap, drag = swipe, hold = long press, wheel = scroll, type to send keys" : "view only"}>
          <video ref={video} muted playsInline autoPlay
            onPointerDown={onDown} onPointerUp={onUp} onContextMenu={(e) => e.preventDefault()}
            onResize={(e) => { const v = e.currentTarget; if (v.videoWidth && v.videoHeight) { const a = v.videoWidth / v.videoHeight; setAspect(a); onAspect?.(a); } }}
            className={canInput ? "interactive" : ""} />
        </div>
        <div className="side-keys">
          <button disabled={!canInput} title="Back" onClick={() => send({ action: "key", key: "back" })}>◀</button>
          <button disabled={!canInput} title="Home" onClick={() => send({ action: "key", key: "home" })}>●</button>
          <button disabled={!canInput} title="Recent apps" onClick={() => send({ action: "key", key: "recents" })}>■</button>
          <button disabled={!canInput} title="Notifications" onClick={() => send({ action: "key", key: "notifications" })}>🔔</button>
          <button disabled={!canInput} title="Quick settings (brightness, Wi-Fi…)" onClick={() => send({ action: "key", key: "quick_settings" })}>☀</button>
          <button title="Full screen (Esc to exit)" onClick={() => {
            if (document.fullscreenElement) document.exitFullscreen(); else stage.current?.requestFullscreen().catch(() => undefined);
          }}>⛶</button>
        </div>
      </div>
      <form className="row" onSubmit={(e) => { e.preventDefault(); if (text) { send({ action: "text", text }); setText(""); } }}>
        <input className="grow" disabled={!canInput} placeholder="Type into the selected text box on the phone" value={text} onChange={(e) => setText(e.target.value)} maxLength={1000} />
        <button disabled={!canInput || !text}>Send</button>
      </form>
      {note && <div className="error small">{note}</div>}
    </div>
  );
}
