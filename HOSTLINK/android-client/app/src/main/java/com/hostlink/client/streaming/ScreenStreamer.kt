package com.hostlink.client.streaming

import android.content.Context
import android.content.Intent
import android.media.projection.MediaProjection
import android.os.Looper
import android.os.Handler
import android.view.Display
import android.hardware.display.DisplayManager
import android.os.Build
import android.util.DisplayMetrics
import android.view.WindowManager
import com.hostlink.client.app.Log
import org.json.JSONArray
import org.json.JSONObject
import org.webrtc.DataChannel
import org.webrtc.DefaultVideoDecoderFactory
import org.webrtc.DefaultVideoEncoderFactory
import org.webrtc.EglBase
import org.webrtc.IceCandidate
import org.webrtc.MediaConstraints
import org.webrtc.MediaStream
import org.webrtc.PeerConnection
import org.webrtc.PeerConnectionFactory
import org.webrtc.RTCStatsReport
import org.webrtc.RtpParameters
import org.webrtc.RtpReceiver
import org.webrtc.RtpSender
import org.webrtc.RtpTransceiver
import org.webrtc.SdpObserver
import org.webrtc.SessionDescription
import org.webrtc.SurfaceTextureHelper
import org.webrtc.VideoSource
import org.webrtc.VideoTrack
import java.util.concurrent.Executors
import java.util.concurrent.ScheduledFuture
import java.util.concurrent.TimeUnit

/**
 * Streams the screen (MediaProjection) to the host dashboard over WebRTC.
 *
 * - The device is the offerer; signalling goes through HLP WEBRTC_SIGNAL messages.
 * - ICE servers (STUN + time-limited TURN credentials) come from the server in SCREEN_STREAM_START.
 * - Adaptive bitrate: WebRTC's congestion control within [maxKbps]; degradation preference BALANCED.
 * - Adaptive resolution: a stats loop steps capture size down when the encoder is
 *   bandwidth/CPU-limited and back up when the link recovers.
 * - Network interruption: ICE disconnected/failed triggers an ICE restart (new offer).
 */
class ScreenStreamer(
    private val context: Context,
    private val projectionData: Intent,
    private val signal: (JSONObject) -> Unit,
    private val onStopped: (String) -> Unit,
) {
    data class Options(val maxWidth: Int, val maxFps: Int, val maxKbps: Int, val iceServers: JSONArray)

    private val exec = Executors.newSingleThreadScheduledExecutor()
    private var eglBase: EglBase? = null
    private var factory: PeerConnectionFactory? = null
    private var pc: PeerConnection? = null
    private var capturer: RotatingScreenCapturer? = null
    private var displayListener: DisplayManager.DisplayListener? = null
    private var capW = 0
    private var capH = 0
    private var source: VideoSource? = null
    private var track: VideoTrack? = null
    private var sender: RtpSender? = null
    private var helper: SurfaceTextureHelper? = null
    private var statsTask: ScheduledFuture<*>? = null
    private var opts: Options? = null
    private var levels: List<Pair<Int, Int>> = emptyList()
    private var level = 0
    private var goodStreak = 0
    private var badStreak = 0
    private var stopped = false

    fun start(o: Options) = exec.execute {
        try {
            opts = o
            ensureFactory()
            val metrics = realMetrics()
            levels = sizeLevels(metrics.widthPixels, metrics.heightPixels, o.maxWidth)
            level = 0
            val (w, h) = levels[0]
            val egl = eglBase!!
            helper = SurfaceTextureHelper.create("HLScreenCapture", egl.eglBaseContext)
            source = factory!!.createVideoSource(true)
            capturer = RotatingScreenCapturer(projectionData, object : MediaProjection.Callback() {
                override fun onStop() {
                    Log.i(TAG, "MediaProjection stopped by system/user")
                    stop("screen capture stopped on the phone")
                }
            }).also {
                it.initialize(helper!!, context, source!!.capturerObserver)
                it.startCapture(w, h, o.maxFps)
            }
            capW = w; capH = h
            watchRotation()
            track = factory!!.createVideoTrack("screen", source).apply { setEnabled(true) }
            createPeer(o)
            Log.i(TAG, "screen capture started ${w}x$h @${o.maxFps}fps max ${o.maxKbps}kbps")
        } catch (e: Exception) {
            Log.e(TAG, "failed to start stream", e)
            stop("failed to start: ${e.message}")
        }
    }

    private fun ensureFactory() {
        if (factory != null) return
        PeerConnectionFactory.initialize(
            PeerConnectionFactory.InitializationOptions.builder(context.applicationContext).createInitializationOptions()
        )
        val egl = EglBase.create().also { eglBase = it }
        factory = PeerConnectionFactory.builder()
            .setVideoEncoderFactory(DefaultVideoEncoderFactory(egl.eglBaseContext, true, true))
            .setVideoDecoderFactory(DefaultVideoDecoderFactory(egl.eglBaseContext))
            .createPeerConnectionFactory()
    }

    private fun createPeer(o: Options) {
        val ice = mutableListOf<PeerConnection.IceServer>()
        for (i in 0 until o.iceServers.length()) {
            val s = o.iceServers.getJSONObject(i)
            val urls = s.optJSONArray("urls")?.let { a -> (0 until a.length()).map { a.getString(it) } } ?: listOf(s.getString("urls"))
            val b = PeerConnection.IceServer.builder(urls)
            if (s.has("username")) b.setUsername(s.getString("username")).setPassword(s.getString("credential"))
            ice += b.createIceServer()
        }
        val cfg = PeerConnection.RTCConfiguration(ice).apply {
            sdpSemantics = PeerConnection.SdpSemantics.UNIFIED_PLAN
            continualGatheringPolicy = PeerConnection.ContinualGatheringPolicy.GATHER_CONTINUALLY
            iceTransportsType = PeerConnection.IceTransportsType.ALL
        }
        pc = factory!!.createPeerConnection(cfg, observer)
        val init = RtpTransceiver.RtpTransceiverInit(RtpTransceiver.RtpTransceiverDirection.SEND_ONLY, listOf("screen"))
        val transceiver = pc!!.addTransceiver(track, init)
        sender = transceiver.sender
        applyEncoding(o.maxKbps, o.maxFps)
        makeOffer(iceRestart = false)
        statsTask = exec.scheduleWithFixedDelay({ adapt() }, 4, 3, TimeUnit.SECONDS)
    }

    private fun applyEncoding(maxKbps: Int, maxFps: Int) {
        val s = sender ?: return
        val params = s.parameters
        // Screen content: keep text sharp, drop frame rate first when the network is slow.
        params.degradationPreference = RtpParameters.DegradationPreference.MAINTAIN_RESOLUTION
        params.encodings.forEach {
            it.maxBitrateBps = maxKbps * 1000
            it.minBitrateBps = 100_000
            it.maxFramerate = maxFps
        }
        s.parameters = params
    }

    private fun makeOffer(iceRestart: Boolean) {
        val c = MediaConstraints()
        if (iceRestart) c.mandatory.add(MediaConstraints.KeyValuePair("IceRestart", "true"))
        pc?.createOffer(object : SimpleSdp() {
            override fun onCreateSuccess(desc: SessionDescription) {
                pc?.setLocalDescription(SimpleSdp(), desc)
                signal(JSONObject().put("kind", "offer").put("sdp", desc.description))
            }
            override fun onCreateFailure(error: String?) { Log.e(TAG, "createOffer failed: $error") }
        }, c)
    }

    /** Handles answer / ICE / bye from the dashboard. */
    fun onSignal(p: JSONObject) = exec.execute {
        val peer = pc ?: return@execute
        when (p.optString("kind")) {
            "answer" -> peer.setRemoteDescription(SimpleSdp(), SessionDescription(SessionDescription.Type.ANSWER, p.getString("sdp")))
            "ice" -> p.optJSONObject("candidate")?.let { c ->
                val cand = c.optString("candidate")
                if (cand.isNotEmpty()) peer.addIceCandidate(IceCandidate(c.optString("sdpMid"), c.optInt("sdpMLineIndex"), cand))
            }
            "bye" -> stop("viewer left")
        }
    }

    /** Re-offer after the control channel reconnects (e.g. phone switched networks). */
    fun renegotiate() = exec.execute { if (pc != null) makeOffer(iceRestart = true) }

    private val observer = object : PeerConnection.Observer {
        override fun onIceCandidate(c: IceCandidate) {
            signal(JSONObject().put("kind", "ice").put("candidate",
                JSONObject().put("candidate", c.sdp).put("sdpMid", c.sdpMid).put("sdpMLineIndex", c.sdpMLineIndex)))
        }
        override fun onIceConnectionChange(state: PeerConnection.IceConnectionState) {
            Log.i(TAG, "ICE $state")
            if (state == PeerConnection.IceConnectionState.FAILED) exec.execute { makeOffer(iceRestart = true) }
        }
        override fun onConnectionChange(newState: PeerConnection.PeerConnectionState) {
            Log.i(TAG, "peer $newState")
            if (newState == PeerConnection.PeerConnectionState.DISCONNECTED) {
                // Give ICE a few seconds to recover on its own, then restart it.
                exec.schedule({ if (pc?.connectionState() == PeerConnection.PeerConnectionState.DISCONNECTED) makeOffer(true) }, 5, TimeUnit.SECONDS)
            }
        }
        override fun onSignalingChange(s: PeerConnection.SignalingState) = Unit
        override fun onIceConnectionReceivingChange(b: Boolean) = Unit
        override fun onIceGatheringChange(s: PeerConnection.IceGatheringState) = Unit
        override fun onIceCandidatesRemoved(c: Array<out IceCandidate>) = Unit
        override fun onAddStream(s: MediaStream) = Unit
        override fun onRemoveStream(s: MediaStream) = Unit
        override fun onDataChannel(d: DataChannel) = Unit
        override fun onRenegotiationNeeded() = Unit
        override fun onAddTrack(r: RtpReceiver, s: Array<out MediaStream>) = Unit
    }

    /** Adaptive resolution based on the encoder's quality limitation and available bandwidth. */
    private fun adapt() {
        val peer = pc ?: return
        peer.getStats { report: RTCStatsReport ->
            var limitation = "none"
            var availableKbps = -1.0
            for (s in report.statsMap.values) {
                if (s.type == "outbound-rtp" && s.members["kind"] == "video") limitation = s.members["qualityLimitationReason"]?.toString() ?: "none"
                if (s.type == "candidate-pair" && s.members["nominated"] == true) {
                    (s.members["availableOutgoingBitrate"] as? Number)?.let { availableKbps = it.toDouble() / 1000 }
                }
            }
            exec.execute { stepResolution(limitation, availableKbps) }
        }
    }

    private fun stepResolution(limitation: String, availableKbps: Double) {
        val o = opts ?: return
        // Scale inside WebRTC. Never call capturer.changeCaptureFormat(): it re-creates the VirtualDisplay,
        // and Android 14+ stops the whole MediaProjection when a second VirtualDisplay is created.
        val src = source ?: return
        val constrained = limitation == "bandwidth" || limitation == "cpu" || (availableKbps in 0.0..250.0)
        // Only lower resolution after ~9 s of continuous trouble (bandwidth estimates start low on every
        // new connection, which used to shrink the picture right away), and never below the second level.
        badStreak = if (constrained) badStreak + 1 else 0
        if (constrained && badStreak >= 3 && level < minOf(1, levels.size - 1)) {
            badStreak = 0
            level++
            goodStreak = 0
            val (w, h) = levels[level]
            src.adaptOutputFormat(w, h, o.maxFps)
            Log.i(TAG, "adapt down to ${w}x$h ($limitation, ${availableKbps.toInt()}kbps)")
        } else if (!constrained && level > 0) {
            if (++goodStreak >= 5) {
                level--
                goodStreak = 0
                val (w, h) = levels[level]
                src.adaptOutputFormat(w, h, o.maxFps)
                Log.i(TAG, "adapt up to ${w}x$h")
            }
        }
    }

    /** Portrait <-> landscape: resize the capture so the picture fills the frame in both orientations. */
    private fun watchRotation() {
        val dm = context.getSystemService(Context.DISPLAY_SERVICE) as DisplayManager
        val l = object : DisplayManager.DisplayListener {
            override fun onDisplayAdded(displayId: Int) = Unit
            override fun onDisplayRemoved(displayId: Int) = Unit
            override fun onDisplayChanged(displayId: Int) {
                if (displayId != Display.DEFAULT_DISPLAY) return
                exec.execute {
                    if (stopped) return@execute
                    val m = realMetrics()
                    val landscape = m.widthPixels > m.heightPixels
                    if (landscape == (capW > capH)) return@execute
                    val t = capW; capW = capH; capH = t
                    capturer?.resize(capW, capH)
                    Log.i(TAG, "rotation: capture now ${capW}x$capH")
                }
            }
        }
        dm.registerDisplayListener(l, Handler(Looper.getMainLooper()))
        displayListener = l
    }

    fun stop(reason: String) = exec.execute {
        if (stopped) return@execute
        stopped = true
        displayListener?.let { (context.getSystemService(Context.DISPLAY_SERVICE) as DisplayManager).unregisterDisplayListener(it) }
        displayListener = null
        statsTask?.cancel(false)
        try { capturer?.stopCapture() } catch (_: Exception) {}
        capturer?.dispose(); capturer = null
        pc?.close(); pc?.dispose(); pc = null
        track?.dispose(); track = null
        source?.dispose(); source = null
        helper?.dispose(); helper = null
        factory?.dispose(); factory = null
        eglBase?.release(); eglBase = null
        Log.i(TAG, "stream stopped: $reason")
        onStopped(reason)
        exec.shutdown()
    }

    private fun realMetrics(): DisplayMetrics {
        val wm = context.getSystemService(Context.WINDOW_SERVICE) as WindowManager
        val m = DisplayMetrics()
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            val b = wm.maximumWindowMetrics.bounds
            m.widthPixels = b.width(); m.heightPixels = b.height()
        } else {
            @Suppress("DEPRECATION") wm.defaultDisplay.getRealMetrics(m)
        }
        return m
    }

    private open class SimpleSdp : SdpObserver {
        override fun onCreateSuccess(desc: SessionDescription) = Unit
        override fun onSetSuccess() = Unit
        override fun onCreateFailure(error: String?) { Log.e(TAG, "sdp create failed: $error") }
        override fun onSetFailure(error: String?) { Log.e(TAG, "sdp set failed: $error") }
    }

    companion object {
        private const val TAG = "stream"

        /** Capture sizes from the requested max width down to ~240px, preserving aspect ratio, even dimensions. */
        fun sizeLevels(screenW: Int, screenH: Int, maxWidth: Int): List<Pair<Int, Int>> {
            val shortSide = minOf(screenW, screenH).coerceAtLeast(2)
            val out = mutableListOf<Pair<Int, Int>>()
            var target = minOf(maxWidth, shortSide)
            while (target >= 240) {
                val scale = target.toDouble() / shortSide
                val w = ((screenW * scale).toInt() / 2) * 2
                val h = ((screenH * scale).toInt() / 2) * 2
                if (out.lastOrNull() != (w to h)) out += w to h
                target = (target * 0.75).toInt()
            }
            if (out.isEmpty()) out += (screenW / 2) * 2 to (screenH / 2) * 2
            return out
        }
    }
}
