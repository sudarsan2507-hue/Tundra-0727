import QRCode from "qrcode";
import { useEffect, useRef, useState } from "react";
import { api } from "../services/api";
import { live } from "../services/live";

export default function PairPage() {
  const [label, setLabel] = useState("");
  const [pairing, setPairing] = useState<{ token: string; expires_at: string; qr_payload: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [paired, setPaired] = useState<string | null>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [left, setLeft] = useState(0);

  useEffect(() => {
    if (pairing && canvas.current) QRCode.toCanvas(canvas.current, pairing.qr_payload, { width: 280, margin: 2, errorCorrectionLevel: "M" });
  }, [pairing]);

  useEffect(() => {
    if (!pairing) return;
    const t = window.setInterval(() => setLeft(Math.max(0, Math.round((new Date(pairing.expires_at).getTime() - Date.now()) / 1000))), 500);
    const off = live.on("device.updated", (e) => { if (Date.now() - new Date(e.device.created_at).getTime() < 15000) setPaired(e.device.name); });
    return () => { window.clearInterval(t); off(); };
  }, [pairing]);

  async function create() {
    setError(null); setPaired(null);
    try { setPairing(await api.createPairing(label)); } catch (e: any) { setError(e.message); }
  }

  return (
    <>
      <h1>Pair a device</h1>
      <div className="card narrow">
        <ol className="steps">
          <li>Install the HOSTLINK Client app on the Android phone you own.</li>
          <li>Generate a one-time pairing code below (valid for 10 minutes, single use).</li>
          <li>In the app tap <b>Scan pairing QR</b> and point the camera at the code.</li>
        </ol>
        <div className="row">
          <input placeholder="Label (optional), e.g. Old Pixel" value={label} onChange={(e) => setLabel(e.target.value)} maxLength={128} />
          <button className="primary" onClick={create}>Generate pairing QR</button>
        </div>
        {error && <div className="error">{error}</div>}
        {pairing && (
          <div className="qr">
            <canvas ref={canvas} />
            <div>
              <p>{left > 0 ? <>Expires in <b>{Math.floor(left / 60)}:{String(left % 60).padStart(2, "0")}</b></> : <span className="error">Expired — generate a new code</span>}</p>
              <p className="muted small">Manual entry (if the camera cannot scan):</p>
              <code className="wrap">{pairing.qr_payload}</code>
              {paired && <p className="ok">✔ Device “{paired}” paired successfully.</p>}
            </div>
          </div>
        )}
      </div>
    </>
  );
}
