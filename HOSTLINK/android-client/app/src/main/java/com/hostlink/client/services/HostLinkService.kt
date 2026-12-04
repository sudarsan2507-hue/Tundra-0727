package com.hostlink.client.services

import android.app.Notification
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.NetworkRequest
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import com.hostlink.client.BuildConfig
import com.hostlink.client.accessibility.HostLinkAccessibilityService
import com.hostlink.client.app.AppUpdater
import com.hostlink.client.app.HostLinkApp
import com.hostlink.client.app.Log
import com.hostlink.client.app.Notifications
import com.hostlink.client.devicemanagement.AppManager
import com.hostlink.client.devicemanagement.DeviceInfoCollector
import com.hostlink.client.devicemanagement.FileTransferManager
import com.hostlink.client.devicemanagement.NetworkDiagnostics
import com.hostlink.client.networking.HlpClient
import com.hostlink.client.networking.HlpMessage
import com.hostlink.client.networking.MessageType
import com.hostlink.client.streaming.ScreenStreamer
import com.hostlink.client.ui.MainActivity
import com.hostlink.client.ui.ScreenConsentActivity
import com.hostlink.client.ui.SessionRequestActivity
import org.json.JSONArray
import org.json.JSONObject
import java.util.concurrent.Executors

/**
 * Foreground service that owns the authenticated host connection and the remote session.
 * A persistent notification is shown while connected, and a separate high-priority
 * notification (with an "End session" action) for the whole duration of a remote session.
 */
class HostLinkService : Service(), HlpClient.Listener {

    data class PendingRequest(val sessionId: String, val requestedBy: String, val capabilities: List<String>, val receivedAt: Long, val timeoutSec: Int)
    data class ActiveSession(val id: String, val requestedBy: String, val granted: Map<String, Boolean>, val startedAt: Long)

    private val app get() = application as HostLinkApp
    private val main = Handler(Looper.getMainLooper())
    private val worker = Executors.newSingleThreadExecutor()
    private lateinit var info: DeviceInfoCollector
    private lateinit var apps: AppManager
    private lateinit var files: FileTransferManager
    private var client: HlpClient? = null
    private var streamer: ScreenStreamer? = null
    private var pendingStream: JSONObject? = null
    private var networkCallback: ConnectivityManager.NetworkCallback? = null

    @Volatile var connectionState: HlpClient.State = HlpClient.State.DISCONNECTED; private set
    @Volatile var connectionDetail: String = ""; private set
    @Volatile var pendingRequest: PendingRequest? = null; private set
    @Volatile var session: ActiveSession? = null; private set
    /** Unused MediaProjection consent (single use on Android 14+). */
    private var projectionConsent: Intent? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        current = this
        info = DeviceInfoCollector(this, app.prefs)
        apps = AppManager(this)
        files = FileTransferManager(this, { app.prefs.serverUrl }) { sid, tid, state, progress, error ->
            val p = JSONObject().put("transfer_id", tid).put("state", state).put("progress", progress)
            if (error != null) p.put("error", error)
            client?.send(MessageType.FILE_TRANSFER_STATUS, p, sid, reliable = state != "transferring")
        }
        goForeground(withProjection = false)
        registerNetworkCallback()
        main.postDelayed(updateCheck, 60_000L)
    }

    /** Every 6 hours: if a newer app build is published, show an "Update available" notification. */
    private val updateCheck: Runnable = object : Runnable {
        override fun run() {
            Thread({
                val info = AppUpdater.checkNewer() ?: return@Thread
                val open = PendingIntent.getActivity(this@HostLinkService, 6,
                    Intent(this@HostLinkService, MainActivity::class.java).putExtra(MainActivity.EXTRA_CHECK_UPDATE, true)
                        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP),
                    PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
                getSystemService(NotificationManager::class.java)!!.notify(Notifications.ID_UPDATE,
                    Notifications.builder(this@HostLinkService, HostLinkApp.CH_CONNECTION)
                        .setContentTitle("HOSTLINK update available (v${info.name})")
                        .setContentText("Tap to update the app")
                        .setContentIntent(open).setAutoCancel(true).build())
            }, "update-check").start()
            main.postDelayed(this, 6 * 60 * 60_000L)
        }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_DISCONNECT -> { disconnect(); return START_NOT_STICKY }
            ACTION_END_SESSION -> endSession("ended by device owner", notifyHost = true)
            ACTION_REJECT -> pendingRequest?.let { rejectSession(it.sessionId, "declined by device owner") }
            else -> connect()
        }
        return START_STICKY
    }

    override fun onDestroy() {
        main.removeCallbacks(updateCheck)
        endSession("HOSTLINK service stopped", notifyHost = true)
        networkCallback?.let { runCatching { getSystemService(ConnectivityManager::class.java)!!.unregisterNetworkCallback(it) } }
        client?.shutdown()
        client = null
        if (current === this) current = null
        super.onDestroy()
    }

    // ------------------------------------------------------------------ connection

    private fun connect() {
        if (client != null) { client?.start(); return }
        val p = app.prefs
        val secret = app.secureStore.getSecret(SECRET_NAME)
        val wsUrl = p.wsUrl
        val deviceId = p.deviceId
        if (secret == null || wsUrl == null || deviceId == null) {
            Log.w(TAG, "not paired; stopping service")
            stopSelf(); return
        }
        client = HlpClient(wsUrl, deviceId, secret, BuildConfig.VERSION_NAME, this).also { it.start() }
    }

    fun disconnect() {
        app.prefs.connectEnabled = false
        endSession("owner disconnected HOSTLINK", notifyHost = true)
        main.postDelayed({
            client?.shutdown(); client = null
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.N) stopForeground(STOP_FOREGROUND_REMOVE)
            else @Suppress("DEPRECATION") stopForeground(true)
            stopSelf()
        }, 300)
        app.accessLog.add("connection.disabled", "owner turned the connection off")
    }

    private fun registerNetworkCallback() {
        val cm = getSystemService(ConnectivityManager::class.java)!!
        val cb = object : ConnectivityManager.NetworkCallback() {
            override fun onAvailable(network: Network) { client?.networkAvailable() }
        }
        runCatching {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.N) cm.registerDefaultNetworkCallback(cb)
            else cm.registerNetworkCallback(NetworkRequest.Builder().addCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET).build(), cb)
        }.onSuccess { networkCallback = cb }
    }

    override fun onState(state: HlpClient.State, detail: String) {
        connectionState = state
        connectionDetail = detail
        main.post {
            updateConnectionNotification()
            listeners.forEach { it() }
        }
        if (state == HlpClient.State.REVOKED) {
            app.accessLog.add("device.revoked", "host revoked this device")
            main.post { endSession("device revoked", notifyHost = false) }
        }
    }

    override fun heartbeatPayload(): JSONObject {
        val b = info.battery()
        return JSONObject().put("battery_percent", b.opt("battery_percent")).put("charging", b.optBoolean("charging"))
    }

    override fun onAuthenticated(info: JSONObject) {
        app.accessLog.add("connection.authenticated", app.prefs.serverUrl ?: "")
        client?.send(MessageType.DEVICE_STATUS, this.info.status())
        val serverOpen = info.optJSONObject("open_session")
        val local = session
        main.post {
            when {
                local != null && serverOpen?.optString("id") == local.id && serverOpen.optString("state") == "active" -> {
                    Log.i(TAG, "resuming session ${local.id} after reconnect")
                    streamer?.renegotiate()
                }
                local != null -> endSession("session no longer active on host", notifyHost = false)
                serverOpen != null && serverOpen.optString("state") == "active" ->
                    // The host thinks a session is active but this process does not (e.g. phone restarted).
                    client?.send(MessageType.SESSION_END, JSONObject().put("reason", "device restarted"), serverOpen.optString("id"), reliable = true)
            }
        }
    }

    override fun onMessage(m: HlpMessage) {
        main.post {
            try { handle(m) } catch (e: Exception) {
                Log.e(TAG, "error handling ${m.type}", e)
                client?.send(MessageType.ERROR, JSONObject().put("code", "INTERNAL").put("message", e.message ?: "error"), m.sessionId)
            }
        }
    }

    // ------------------------------------------------------------------ message handling (main thread)

    private fun handle(m: HlpMessage) {
        val p = m.payload
        when (m.type) {
            MessageType.SESSION_REQUEST -> onSessionRequest(m)
            MessageType.SESSION_END -> if (session?.id == m.sessionId || pendingRequest?.sessionId == m.sessionId) {
                pendingRequest = null
                getSystemService(NotificationManager::class.java)!!.cancel(Notifications.ID_SESSION_REQUEST)
                endSession("host: ${p.optString("reason", "ended")}", notifyHost = false)
            }
            MessageType.SCREEN_STREAM_START -> if (requireGrant(m, "screen")) startStreamRequested(p)
            MessageType.SCREEN_STREAM_STOP -> stopStream("host stopped viewing")
            MessageType.WEBRTC_SIGNAL -> if (requireGrant(m, "screen")) streamer?.onSignal(p)
            MessageType.REMOTE_INPUT -> if (requireGrant(m, "remote_input")) {
                val svc = HostLinkAccessibilityService.instance
                val err = if (svc == null) "accessibility service is not enabled on the phone" else svc.perform(p)
                if (err != null) sendError(m.sessionId, "INPUT_FAILED", err)
            }
            MessageType.COMMAND_REQUEST -> runCommand(m)
            MessageType.FILE_TRANSFER_REQUEST -> if (requireGrant(m, "files")) files.onRequest(m.sessionId!!, p)
            MessageType.FILE_TRANSFER_STATUS -> if (p.optString("state") == "cancelled") files.cancel(p.optString("transfer_id"), fromHost = true)
            else -> Log.d(TAG, "ignored ${m.type}")
        }
    }

    private fun sendError(sessionId: String?, code: String, message: String) {
        client?.send(MessageType.ERROR, JSONObject().put("code", code).put("message", message), sessionId)
    }

    /** Every remote operation is checked against the session the owner accepted and the owner's grants. */
    private fun requireGrant(m: HlpMessage, capability: String): Boolean {
        val s = session
        val ok = s != null && s.id == m.sessionId && s.granted[capability] == true && app.prefs.allowed(capability)
        if (!ok) {
            Log.w(TAG, "refused ${m.type}: '$capability' not granted for session ${m.sessionId}")
            sendError(m.sessionId, "NOT_PERMITTED", "'$capability' is not granted on the phone")
        }
        return ok
    }

    private fun onSessionRequest(m: HlpMessage) {
        val sid = m.sessionId ?: return
        if (session != null || pendingRequest != null) {
            client?.send(MessageType.SESSION_REJECT, JSONObject().put("reason", "another session is in progress"), sid, reliable = true)
            return
        }
        val caps = m.payload.optJSONArray("capabilities")?.let { a -> (0 until a.length()).map { a.getString(it) } } ?: emptyList()
        val req = PendingRequest(sid, m.payload.optString("requested_by", "host"), caps, System.currentTimeMillis(),
            m.payload.optInt("timeout_seconds", 60))
        pendingRequest = req
        app.accessLog.add("session.requested", "by ${req.requestedBy}: ${caps.joinToString()}")
        val open = PendingIntent.getActivity(this, 1, Intent(this, SessionRequestActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val decline = PendingIntent.getBroadcast(this, 2, Intent(this, NotificationActionReceiver::class.java).setAction(ACTION_REJECT),
            PendingIntent.FLAG_IMMUTABLE)
        val n = Notifications.builder(this, HostLinkApp.CH_SESSION)
            .setContentTitle("Remote session request from ${req.requestedBy}")
            .setContentText("Tap to review what they want to access")
            .setContentIntent(open)
            .addAction(Notification.Action.Builder(null, "Decline", decline).build())
            .setCategory(Notification.CATEGORY_CALL)
            .setPriority(Notification.PRIORITY_MAX)
            .setAutoCancel(true)
            .apply { if (Build.VERSION.SDK_INT >= 26) setTimeoutAfter(req.timeoutSec * 1000L) }
            .build()
        getSystemService(NotificationManager::class.java)!!.notify(Notifications.ID_SESSION_REQUEST, n)
        // Show the request on screen straight away. Android lets an app with its accessibility
        // service on open a screen from the background; otherwise the notification is the way in.
        if (HostLinkAccessibilityService.isEnabled(this)) runCatching {
            startActivity(Intent(this, SessionRequestActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        }.onFailure { Log.w(TAG, "could not open the request screen", it) }
        main.postDelayed({
            if (pendingRequest === req) {
                pendingRequest = null
                // Below Android 8.0 notifications cannot time out by themselves.
                getSystemService(NotificationManager::class.java)!!.cancel(Notifications.ID_SESSION_REQUEST)
                listeners.forEach { it() }
            }
        }, req.timeoutSec * 1000L)
        listeners.forEach { it() }
    }

    /** Called by SessionRequestActivity after the owner chose what to allow. */
    fun acceptSession(granted: Map<String, Boolean>, consent: Intent?) {
        val req = pendingRequest ?: return
        pendingRequest = null
        getSystemService(NotificationManager::class.java)!!.cancel(Notifications.ID_SESSION_REQUEST)
        val effective = granted.mapValues { (k, v) -> v && app.prefs.allowed(k) && (k != "screen" || consent != null) }
        projectionConsent = consent
        session = ActiveSession(req.sessionId, req.requestedBy, effective, System.currentTimeMillis())
        val g = JSONObject(); effective.forEach { (k, v) -> g.put(k, v) }
        client?.send(MessageType.SESSION_ACCEPT, JSONObject().put("granted", g), req.sessionId, reliable = true)
        app.accessLog.add("session.accepted", "${req.requestedBy}; granted: ${effective.filterValues { it }.keys.joinToString()}")
        showSessionNotification()
        listeners.forEach { it() }
    }

    fun rejectSession(sessionId: String, reason: String) {
        if (pendingRequest?.sessionId == sessionId) pendingRequest = null
        getSystemService(NotificationManager::class.java)!!.cancel(Notifications.ID_SESSION_REQUEST)
        client?.send(MessageType.SESSION_REJECT, JSONObject().put("reason", reason), sessionId, reliable = true)
        app.accessLog.add("session.rejected", reason)
        listeners.forEach { it() }
    }

    fun endSession(reason: String, notifyHost: Boolean) {
        val s = session ?: return
        session = null
        stopStream(reason)
        files.cancelAll()
        projectionConsent = null
        if (notifyHost) client?.send(MessageType.SESSION_END, JSONObject().put("reason", reason), s.id, reliable = true)
        getSystemService(NotificationManager::class.java)!!.cancel(Notifications.ID_SESSION_ACTIVE)
        val mins = (System.currentTimeMillis() - s.startedAt) / 60000
        app.accessLog.add("session.ended", "$reason (${mins} min)")
        listeners.forEach { it() }
    }

    // ------------------------------------------------------------------ screen streaming

    private fun startStreamRequested(p: JSONObject) {
        val consent = projectionConsent
        if (consent == null) {
            // Android requires the owner's consent for each capture on Android 14+.
            pendingStream = p
            val pi = PendingIntent.getActivity(this, 3, Intent(this, ScreenConsentActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
            getSystemService(NotificationManager::class.java)!!.notify(Notifications.ID_SCREEN_CONSENT,
                Notifications.builder(this, HostLinkApp.CH_SESSION).setContentTitle("Host wants to view your screen")
                    .setContentText("Tap to allow screen sharing for this session").setContentIntent(pi).setAutoCancel(true)
                    .setPriority(Notification.PRIORITY_MAX).build())
            client?.send(MessageType.SCREEN_STREAM_STOP, JSONObject().put("pending", true).put("reason", "waiting for the owner to allow screen capture on the phone"), session?.id)
            return
        }
        if (Build.VERSION.SDK_INT >= 34) projectionConsent = null // token is single-use
        streamer?.let { old -> streamer = null; old.stop("restarting") }
        goForeground(withProjection = true)
        val sid = session?.id
        var self: ScreenStreamer? = null
        val s = ScreenStreamer(this, consent,
            signal = { payload -> client?.send(MessageType.WEBRTC_SIGNAL, payload, sid) },
            onStopped = { why -> main.post { onStreamStopped(self, sid, why) } })
        self = s
        streamer = s
        s.start(ScreenStreamer.Options(
            maxWidth = p.optInt("max_width", 720), maxFps = p.optInt("max_fps", 15), maxKbps = p.optInt("max_kbps", 1500),
            iceServers = p.optJSONArray("ice_servers") ?: JSONArray()))
        client?.send(MessageType.SCREEN_STREAM_START, JSONObject().put("width_limit", p.optInt("max_width", 720)), sid)
        app.accessLog.add("screen.sharing_started", "")
        showSessionNotification()
    }

    /** Result of ScreenConsentActivity. */
    fun onScreenConsent(data: Intent?) {
        getSystemService(NotificationManager::class.java)!!.cancel(Notifications.ID_SCREEN_CONSENT)
        val p = pendingStream ?: return
        pendingStream = null
        if (data == null) {
            client?.send(MessageType.SCREEN_STREAM_STOP, JSONObject().put("reason", "owner declined screen capture"), session?.id)
            return
        }
        projectionConsent = data
        startStreamRequested(p)
    }

    private fun stopStream(reason: String) {
        val s = streamer ?: return
        streamer = null
        s.stop(reason)
        goForeground(withProjection = false)
        session?.let { client?.send(MessageType.SCREEN_STREAM_STOP, JSONObject().put("reason", reason), it.id) }
        app.accessLog.add("screen.sharing_stopped", reason)
    }

    private fun onStreamStopped(which: ScreenStreamer?, sessionId: String?, why: String) {
        if (which == null || streamer !== which) return // an older, replaced stream
        streamer = null
        goForeground(withProjection = false)
        if (sessionId != null && session?.id == sessionId) {
            client?.send(MessageType.SCREEN_STREAM_STOP, JSONObject().put("reason", why), sessionId)
            showSessionNotification()
        }
        app.accessLog.add("screen.sharing_stopped", why)
    }

    // ------------------------------------------------------------------ commands

    private val commandCapability = mapOf(
        "device.info" to "device_info", "storage.info" to "device_info", "network.diagnostics" to "device_info",
        "apps.list" to "apps", "apps.info" to "apps", "apps.launch" to "apps", "apps.install" to "apps",
    )

    private fun runCommand(m: HlpMessage) {
        val p = m.payload
        val id = p.optString("command_id")
        val cmd = p.optString("command")
        val args = p.optJSONObject("args") ?: JSONObject()
        val cap = commandCapability[cmd]
        fun respond(ok: Boolean, result: JSONObject?, error: String?) {
            val r = JSONObject().put("command_id", id).put("ok", ok).put("result", result ?: JSONObject())
            if (error != null) r.put("error", error)
            client?.send(MessageType.COMMAND_RESPONSE, r, m.sessionId, reliable = true)
        }
        if (cap == null) return respond(false, null, "unknown command $cmd")
        if (!requireGrant(m, cap)) return respond(false, null, "'$cap' not granted on the phone")
        app.accessLog.add("command", "$cmd ${args.optString("package")}".trim())
        worker.execute {
            try {
                val result = when (cmd) {
                    "device.info" -> info.full()
                    "storage.info" -> JSONObject().put("storage", info.storage()).put("memory", info.memory())
                    "network.diagnostics" -> NetworkDiagnostics(info).run(app.prefs.serverUrl ?: "", client?.lastRttMs ?: -1)
                    "apps.list" -> apps.list()
                    "apps.info" -> apps.info(args.getString("package"))
                    "apps.launch" -> apps.launch(args.getString("package"))
                    "apps.install" -> {
                        val f = files.receivedFile(args.getString("transfer_id")) ?: throw IllegalArgumentException("APK transfer not found on phone")
                        apps.install(f)
                    }
                    else -> throw IllegalArgumentException("unknown command")
                }
                respond(true, result, null)
            } catch (e: Exception) {
                Log.w(TAG, "command $cmd failed", e)
                respond(false, null, e.message ?: e.javaClass.simpleName)
            }
        }
    }

    // ------------------------------------------------------------------ notifications

    private fun goForeground(withProjection: Boolean) {
        val n = connectionNotification()
        when {
            Build.VERSION.SDK_INT >= 34 -> {
                var type = ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE
                if (withProjection) type = type or ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION
                startForeground(Notifications.ID_CONNECTION, n, type)
            }
            Build.VERSION.SDK_INT >= 29 && withProjection ->
                startForeground(Notifications.ID_CONNECTION, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION)
            else -> startForeground(Notifications.ID_CONNECTION, n)
        }
    }

    private fun connectionNotification(): Notification {
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        val text = when (connectionState) {
            HlpClient.State.CONNECTED -> "Connected to ${app.prefs.serverUrl?.substringAfter("://")}"
            else -> connectionDetail.ifBlank { "Starting…" }
        }
        return Notifications.builder(this, HostLinkApp.CH_CONNECTION)
            .setContentTitle("HOSTLINK")
            .setContentText(text)
            .setContentIntent(open)
            .setOngoing(true)
            .build()
    }

    private fun updateConnectionNotification() {
        getSystemService(NotificationManager::class.java)!!.notify(Notifications.ID_CONNECTION, connectionNotification())
    }

    private fun showSessionNotification() {
        val s = session ?: return
        val end = PendingIntent.getBroadcast(this, 4, Intent(this, NotificationActionReceiver::class.java).setAction(ACTION_END_SESSION),
            PendingIntent.FLAG_IMMUTABLE)
        val open = PendingIntent.getActivity(this, 5, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        val what = buildList {
            if (streamer != null) add("viewing your screen")
            if (s.granted["remote_input"] == true) add("can control")
            if (s.granted["files"] == true) add("files")
            if (s.granted["apps"] == true) add("apps")
        }.joinToString(", ").ifBlank { "device info" }
        val n = Notifications.builder(this, HostLinkApp.CH_SESSION)
            .setContentTitle("Remote session active — ${s.requestedBy}")
            .setContentText("Host $what. Tap End to stop immediately.")
            .setOngoing(true)
            .setUsesChronometer(true)
            .setWhen(s.startedAt)
            .setContentIntent(open)
            .addAction(Notification.Action.Builder(null, "End session", end).build())
            .setPriority(Notification.PRIORITY_HIGH)
            .build()
        getSystemService(NotificationManager::class.java)!!.notify(Notifications.ID_SESSION_ACTIVE, n)
    }

    fun onFilePicked(transferId: String, uri: android.net.Uri?) = files.upload(transferId, uri)

    companion object {
        private const val TAG = "service"
        const val SECRET_NAME = "device_secret"
        const val ACTION_CONNECT = "com.hostlink.client.CONNECT"
        const val ACTION_DISCONNECT = "com.hostlink.client.DISCONNECT"
        const val ACTION_END_SESSION = "com.hostlink.client.END_SESSION"
        const val ACTION_REJECT = "com.hostlink.client.REJECT_SESSION"

        @Volatile var current: HostLinkService? = null
            private set

        /** UI refresh callbacks (main thread). */
        val listeners = mutableListOf<() -> Unit>()

        fun start(context: Context, action: String = ACTION_CONNECT) {
            val i = Intent(context, HostLinkService::class.java).setAction(action)
            if (Build.VERSION.SDK_INT >= 26) context.startForegroundService(i) else context.startService(i)
        }
    }
}
