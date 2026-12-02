package com.hostlink.client.networking

import com.hostlink.client.app.Log
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import org.json.JSONArray
import org.json.JSONObject
import java.util.UUID
import java.util.concurrent.TimeUnit
import kotlin.random.Random

/**
 * Authenticated HLP connection over WSS with heartbeats, ACKs and automatic reconnection.
 * All protocol state is confined to a single-threaded coroutine dispatcher.
 */
@OptIn(ExperimentalCoroutinesApi::class)
class HlpClient(
    private val wsUrl: String,
    private val deviceId: String,
    private val secret: ByteArray,
    private val appVersion: String,
    private val listener: Listener,
) {
    enum class State { DISCONNECTED, CONNECTING, AUTHENTICATING, CONNECTED, WAITING_RETRY, REVOKED, AUTH_FAILED }

    interface Listener {
        fun onState(state: State, detail: String)
        fun onAuthenticated(info: JSONObject)
        fun onMessage(m: HlpMessage)
        fun heartbeatPayload(): JSONObject = JSONObject()
    }

    private enum class Phase { IDLE, HELLO_SENT, RESPONSE_SENT, READY }

    private val dispatcher = Dispatchers.IO.limitedParallelism(1)
    private val scope = CoroutineScope(SupervisorJob() + dispatcher)
    private val http = OkHttpClient.Builder()
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(0, TimeUnit.MILLISECONDS)
        .pingInterval(20, TimeUnit.SECONDS) // WebSocket-level keepalive for NAT/mobile networks
        .build()

    @Volatile var state: State = State.DISCONNECTED
        private set
    @Volatile var lastRttMs: Long = -1
        private set

    private var ws: WebSocket? = null
    private var phase = Phase.IDLE
    private var key: ByteArray? = null
    private var seq = 0L
    private var clientNonce = ""
    private var version = Hlp.VERSION
    private var clockOffsetMs = 0L
    private var guard = ReplayGuard()
    private var heartbeatJob: Job? = null
    private var retryJob: Job? = null
    private var attempt = 0
    private var wanted = false
    private var lastRx = 0L
    private val pingSent = HashMap<String, Long>()
    private val outbox = LinkedHashMap<String, Triple<MessageType, JSONObject, String?>>()

    fun start() = scope.launch {
        wanted = true
        if (ws == null && state != State.REVOKED) connect()
    }

    fun stop() = scope.launch {
        wanted = false
        retryJob?.cancel()
        teardown("stopped by owner")
        ws?.close(1000, "client stopping")
        ws = null
        setState(State.DISCONNECTED, "disconnected")
    }

    fun shutdown() {
        stop()
        scope.launch { delay(500); http.dispatcher.executorService.shutdown(); scope.cancel() }
    }

    /** Called when Android reports a new usable network: skip the backoff and reconnect now. */
    fun networkAvailable() = scope.launch {
        if (wanted && (state == State.WAITING_RETRY || state == State.DISCONNECTED)) {
            retryJob?.cancel()
            attempt = 0
            connect()
        }
    }

    /**
     * Sends a message on the authenticated channel. With [reliable] the message is kept until
     * the server ACKs it and re-sent after a reconnect.
     */
    fun send(type: MessageType, payload: JSONObject = JSONObject(), sessionId: String? = null, reliable: Boolean = false) =
        scope.launch {
            val id = UUID.randomUUID().toString()
            if (reliable) outbox[id] = Triple(type, payload, sessionId)
            if (phase == Phase.READY) transmit(type, payload, sessionId, reliable, id)
            else if (!reliable) Log.w(TAG, "dropping ${type.name}: not connected")
        }

    private fun transmit(type: MessageType, payload: JSONObject, sessionId: String?, ack: Boolean, id: String) {
        val socket = ws ?: return
        seq += 1
        val body = HlpCodec.body(type, payload, seq, sessionId, ack, id, System.currentTimeMillis() + clockOffsetMs)
        if (!socket.send(HlpCodec.frame(body, key))) Log.w(TAG, "send queue full / closed for ${type.name}")
    }

    private fun connect() {
        retryJob?.cancel()
        setState(State.CONNECTING, "connecting to $wsUrl")
        phase = Phase.IDLE
        key = null
        seq = 0
        val req = Request.Builder().url(wsUrl).header("User-Agent", "HostLinkClient/$appVersion").build()
        ws = http.newWebSocket(req, object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                scope.launch { if (webSocket === ws) sendHello() }
            }

            override fun onMessage(webSocket: WebSocket, text: String) {
                scope.launch { if (webSocket === ws) handleText(text) }
            }

            override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
                webSocket.close(code, null)
            }

            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                scope.launch { if (webSocket === ws) onDisconnected(code, reason) }
            }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                scope.launch { if (webSocket === ws) onDisconnected(-1, t.message ?: t.javaClass.simpleName) }
            }
        })
    }

    private fun sendHello() {
        setState(State.AUTHENTICATING, "authenticating")
        clientNonce = HlpCrypto.nonce()
        val hello = JSONObject()
            .put("stage", "hello")
            .put("device_id", deviceId)
            .put("client_nonce", clientNonce)
            .put("versions", JSONArray(Hlp.SUPPORTED))
            .put("app_version", appVersion)
        seq += 1
        ws?.send(HlpCodec.frame(HlpCodec.body(MessageType.DEVICE_AUTH, hello, seq), null))
        phase = Phase.HELLO_SENT
    }

    private fun handleText(text: String) {
        lastRx = System.currentTimeMillis()
        try {
            when (phase) {
                Phase.HELLO_SENT -> onChallenge(HlpCodec.decode(text, null))
                Phase.RESPONSE_SENT -> onAuthResult(text)
                Phase.READY -> onAuthenticatedMessage(HlpCodec.decode(text, key))
                Phase.IDLE -> Log.w(TAG, "message before hello ignored")
            }
        } catch (e: HlpException) {
            Log.w(TAG, "protocol error ${e.code}: ${e.message}")
            if (e.fatal) ws?.close(4400, e.code)
        } catch (e: Exception) {
            Log.e(TAG, "error handling message", e)
        }
    }

    private fun onChallenge(m: HlpMessage) {
        if (m.type == MessageType.ERROR) return handleServerError(m.payload)
        if (m.type != MessageType.DEVICE_AUTH || m.payload.optString("stage") != "challenge") {
            throw HlpException("AUTH_FAILED", "expected challenge", true)
        }
        val serverNonce = m.payload.getString("server_nonce")
        version = m.payload.optString("version", Hlp.VERSION)
        val proof = HlpCrypto.authProof(secret, version, deviceId, clientNonce, serverNonce)
        seq += 1
        ws?.send(HlpCodec.frame(HlpCodec.body(MessageType.DEVICE_AUTH, JSONObject().put("stage", "response").put("proof", proof), seq), null))
        key = HlpCrypto.messageKey(secret, clientNonce, serverNonce)
        pendingServerProof = HlpCrypto.serverProof(secret, version, deviceId, clientNonce, serverNonce)
        phase = Phase.RESPONSE_SENT
    }

    private var pendingServerProof = ""

    private fun onAuthResult(text: String) {
        val m = try {
            HlpCodec.decode(text, key)
        } catch (e: HlpException) {
            // Errors during auth are sent unsigned.
            val plain = HlpCodec.decode(text, null)
            if (plain.type == MessageType.ERROR) return handleServerError(plain.payload)
            throw e
        }
        if (m.type != MessageType.DEVICE_AUTH || m.payload.optString("stage") != "ok") throw HlpException("AUTH_FAILED", "unexpected ${m.type}", true)
        if (!HlpCrypto.constantTimeEquals(pendingServerProof, m.payload.optString("server_proof"))) {
            // Mutual authentication: the server must also know our secret.
            throw HlpException("AUTH_FAILED", "server failed to prove identity", true)
        }
        clockOffsetMs = m.payload.optLong("server_time", System.currentTimeMillis()) - System.currentTimeMillis()
        guard = ReplayGuard(clockOffsetMs = { clockOffsetMs })
        guard.check(m)
        phase = Phase.READY
        attempt = 0
        setState(State.CONNECTED, "connected")
        startHeartbeat(m.payload.optInt("heartbeat_interval", 25))
        listener.onAuthenticated(m.payload)
        outbox.forEach { (id, v) -> transmit(v.first, v.second, v.third, true, id) }
    }

    private fun onAuthenticatedMessage(m: HlpMessage) {
        guard.check(m)
        if (m.ack && m.type != MessageType.ACK) transmit(MessageType.ACK, JSONObject().put("ref", m.id), null, false, UUID.randomUUID().toString())
        when (m.type) {
            MessageType.ACK -> outbox.remove(m.payload.optString("ref"))
            MessageType.DEVICE_HEARTBEAT -> pingSent.remove(m.payload.optString("pong"))?.let { lastRttMs = System.currentTimeMillis() - it }
            MessageType.ERROR -> {
                Log.w(TAG, "server error: ${m.payload}")
                listener.onMessage(m)
            }
            else -> listener.onMessage(m)
        }
    }

    private fun handleServerError(p: JSONObject) {
        val code = p.optString("code")
        val msg = p.optString("message")
        Log.w(TAG, "server rejected connection: $code $msg")
        when (code) {
            "REVOKED" -> { wanted = false; setState(State.REVOKED, "This device was revoked by the host. Pair again.") }
            "AUTH_FAILED" -> setState(State.AUTH_FAILED, "Authentication failed: $msg")
            else -> setState(State.WAITING_RETRY, "$code: $msg")
        }
    }

    private fun startHeartbeat(intervalSec: Int) {
        heartbeatJob?.cancel()
        heartbeatJob = scope.launch {
            while (isActive && phase == Phase.READY) {
                delay(intervalSec * 1000L)
                if (System.currentTimeMillis() - lastRx > intervalSec * 3000L) {
                    Log.w(TAG, "no traffic for ${intervalSec * 3}s; reconnecting")
                    ws?.cancel()
                    return@launch
                }
                val id = UUID.randomUUID().toString()
                pingSent[id] = System.currentTimeMillis()
                if (pingSent.size > 20) pingSent.remove(pingSent.keys.first())
                transmit(MessageType.DEVICE_HEARTBEAT, listener.heartbeatPayload(), null, false, id)
            }
        }
    }

    private fun teardown(reason: String) {
        heartbeatJob?.cancel()
        phase = Phase.IDLE
        key = null
        Log.i(TAG, "connection down: $reason")
    }

    private fun onDisconnected(code: Int, reason: String) {
        ws = null
        teardown("code=$code $reason")
        when {
            state == State.REVOKED || code == 4403 -> { wanted = false; setState(State.REVOKED, "This device was revoked by the host. Pair again.") }
            state == State.AUTH_FAILED || code == 4401 -> scheduleRetry(5 * 60_000L, "authentication failed; retrying in 5 min")
            !wanted -> setState(State.DISCONNECTED, "disconnected")
            code == 4409 -> scheduleRetry(30_000L, "connection replaced by another session")
            else -> {
                val base = minOf(60_000L, 1000L shl minOf(attempt, 6))
                attempt++
                scheduleRetry(base + Random.nextLong(0, 1000), "connection lost ($reason)")
            }
        }
    }

    private fun scheduleRetry(delayMs: Long, why: String) {
        if (!wanted) return
        setState(State.WAITING_RETRY, "$why — retry in ${delayMs / 1000}s")
        retryJob?.cancel()
        retryJob = scope.launch {
            delay(delayMs)
            if (wanted) connect()
        }
    }

    private fun setState(s: State, detail: String) {
        state = s
        listener.onState(s, detail)
    }

    companion object { private const val TAG = "hlp" }
}
