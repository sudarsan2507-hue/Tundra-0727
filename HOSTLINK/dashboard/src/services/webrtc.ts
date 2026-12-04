// Receives the device's screen over WebRTC. The device is the offerer (it owns the
// MediaProjection video track); the dashboard answers with a receive-only transceiver.
import { live } from "./live";

export interface StreamStats {
  fps: number; kbps: number; packetsLost: number; jitterMs: number; rttMs: number | null;
  width: number; height: number; route: string; quality: "good" | "fair" | "poor" | "unknown";
}

export class ScreenViewer {
  private pc: RTCPeerConnection;
  private lastBytes = 0;
  private lastTs = 0;
  private pendingIce: RTCIceCandidateInit[] = [];

  constructor(private sessionId: string, iceServers: RTCIceServer[], onTrack: (s: MediaStream) => void,
    onState: (s: RTCPeerConnectionState) => void, forceRelay = false) {
    // forceRelay: only use TURN candidates (diagnostics: proves the relay path works).
    this.pc = new RTCPeerConnection({ iceServers, iceTransportPolicy: forceRelay ? "relay" : "all" });
    this.pc.ontrack = (e) => {
      // Remote control needs the picture now, not smooth: ask Chrome to keep almost no
      // jitter buffer (newer name first, older Chrome/WebView name second).
      const r = e.receiver as RTCRtpReceiver & { jitterBufferTarget?: number; playoutDelayHint?: number };
      try { r.jitterBufferTarget = 0; } catch { /* not supported */ }
      try { r.playoutDelayHint = 0; } catch { /* not supported */ }
      onTrack(e.streams[0] ?? new MediaStream([e.track]));
    };
    this.pc.onicecandidate = (e) => {
      if (e.candidate) live.send({ type: "signal", session_id: sessionId, data: { kind: "ice", candidate: e.candidate.toJSON() } });
    };
    this.pc.onconnectionstatechange = () => onState(this.pc.connectionState);
  }

  async handleSignal(data: { kind: string; sdp?: string; candidate?: RTCIceCandidateInit }) {
    if (data.kind === "offer" && data.sdp) {
      await this.pc.setRemoteDescription({ type: "offer", sdp: data.sdp });
      for (const c of this.pendingIce.splice(0)) await this.pc.addIceCandidate(c).catch(() => undefined);
      const answer = await this.pc.createAnswer();
      await this.pc.setLocalDescription(answer);
      live.send({ type: "signal", session_id: this.sessionId, data: { kind: "answer", sdp: answer.sdp } });
    } else if (data.kind === "ice" && data.candidate) {
      if (!this.pc.remoteDescription) this.pendingIce.push(data.candidate);
      else await this.pc.addIceCandidate(data.candidate).catch((e) => console.warn("bad ICE candidate", e));
    } else if (data.kind === "bye") {
      this.close();
    }
  }

  async stats(): Promise<StreamStats | null> {
    const report = await this.pc.getStats();
    let fps = 0, kbps = 0, lost = 0, jitter = 0, w = 0, h = 0, rtt: number | null = null, route = "-";
    const candidates = new Map<string, any>();
    report.forEach((s: any) => { if (s.type === "local-candidate" || s.type === "remote-candidate") candidates.set(s.id, s); });
    report.forEach((s: any) => {
      if (s.type === "inbound-rtp" && s.kind === "video") {
        fps = s.framesPerSecond ?? 0; lost = s.packetsLost ?? 0; jitter = (s.jitter ?? 0) * 1000;
        w = s.frameWidth ?? 0; h = s.frameHeight ?? 0;
        if (this.lastTs) kbps = ((s.bytesReceived - this.lastBytes) * 8) / (s.timestamp - this.lastTs);
        this.lastBytes = s.bytesReceived; this.lastTs = s.timestamp;
      }
      if (s.type === "candidate-pair" && s.nominated && s.state === "succeeded") {
        rtt = s.currentRoundTripTime != null ? s.currentRoundTripTime * 1000 : null;
        const l = candidates.get(s.localCandidateId), r = candidates.get(s.remoteCandidateId);
        route = `${l?.candidateType ?? "?"} → ${r?.candidateType ?? "?"}${l?.candidateType === "relay" || r?.candidateType === "relay" ? " (TURN)" : ""}`;
      }
    });
    let quality: StreamStats["quality"] = "unknown";
    if (fps > 0) quality = fps >= 10 && (rtt ?? 0) < 250 ? "good" : fps >= 4 ? "fair" : "poor";
    return { fps, kbps: Math.max(0, Math.round(kbps)), packetsLost: lost, jitterMs: Math.round(jitter), rttMs: rtt && Math.round(rtt), width: w, height: h, route, quality };
  }

  close() { this.pc.close(); }
}
