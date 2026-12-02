package com.hostlink.client.networking

import org.json.JSONObject
import java.security.MessageDigest
import java.security.SecureRandom
import java.util.UUID
import javax.crypto.Mac
import javax.crypto.spec.SecretKeySpec

/**
 * HOSTLINK Protocol (HLP) v1 — see docs/PROTOCOL.md.
 *
 * Frame: {"hlp":"1.0","body":"<JSON string>","mac":"<hex HMAC-SHA256(body)>"}
 * The MAC covers the exact body string, so no JSON canonicalisation is needed.
 */
object Hlp {
    const val VERSION = "1.0"
    val SUPPORTED = listOf("1.0")
    const val MAX_FRAME_CHARS = 256 * 1024
}

enum class MessageType {
    DEVICE_REGISTER, DEVICE_AUTH, DEVICE_HEARTBEAT, DEVICE_STATUS,
    SESSION_REQUEST, SESSION_ACCEPT, SESSION_REJECT, SESSION_END,
    SCREEN_STREAM_START, SCREEN_STREAM_STOP, WEBRTC_SIGNAL, REMOTE_INPUT,
    COMMAND_REQUEST, COMMAND_RESPONSE, FILE_TRANSFER_REQUEST, FILE_TRANSFER_STATUS,
    ACK, ERROR;

    companion object {
        fun parse(s: String): MessageType? = entries.firstOrNull { it.name == s }
    }
}

class HlpException(val code: String, message: String, val fatal: Boolean = false) : Exception(message)

data class HlpMessage(
    val id: String,
    val type: MessageType,
    val ts: Long,
    val seq: Long,
    val sessionId: String?,
    val ack: Boolean,
    val payload: JSONObject,
)

/** Established primitives only: HMAC-SHA256 (javax.crypto) and HKDF (RFC 5869) built on it. */
object HlpCrypto {
    private val rng = SecureRandom()

    fun hmac(key: ByteArray, data: ByteArray): ByteArray {
        val mac = Mac.getInstance("HmacSHA256")
        mac.init(SecretKeySpec(key, "HmacSHA256"))
        return mac.doFinal(data)
    }

    /** RFC 5869 HKDF-SHA256 (single expand block, length <= 32). */
    fun hkdf(ikm: ByteArray, salt: ByteArray, info: ByteArray, length: Int = 32): ByteArray {
        require(length in 1..32)
        val prk = hmac(salt, ikm)
        return hmac(prk, info + byteArrayOf(1)).copyOf(length)
    }

    fun authProof(secret: ByteArray, version: String, deviceId: String, clientNonce: String, serverNonce: String): String =
        hex(hmac(secret, "HLP-AUTH|$version|$deviceId|$clientNonce|$serverNonce".toByteArray()))

    fun serverProof(secret: ByteArray, version: String, deviceId: String, clientNonce: String, serverNonce: String): String =
        hex(hmac(secret, "HLP-SERVER|$version|$deviceId|$clientNonce|$serverNonce".toByteArray()))

    fun messageKey(secret: ByteArray, clientNonce: String, serverNonce: String): ByteArray =
        hkdf(secret, (serverNonce + clientNonce).toByteArray(), "HLP-v1 message key".toByteArray())

    fun nonce(): String = ByteArray(16).also { rng.nextBytes(it) }.let(::hex)

    fun hex(b: ByteArray): String = b.joinToString("") { "%02x".format(it) }

    fun constantTimeEquals(a: String, b: String): Boolean =
        MessageDigest.isEqual(a.toByteArray(), b.toByteArray())
}

object HlpCodec {
    fun body(type: MessageType, payload: JSONObject, seq: Long, sessionId: String? = null, ack: Boolean = false,
             id: String = UUID.randomUUID().toString(), ts: Long = System.currentTimeMillis()): String =
        JSONObject()
            .put("id", id)
            .put("type", type.name)
            .put("ts", ts)
            .put("seq", seq)
            .put("session_id", sessionId ?: JSONObject.NULL)
            .put("ack", ack)
            .put("payload", payload)
            .toString()

    fun frame(body: String, key: ByteArray?): String {
        val f = JSONObject().put("hlp", Hlp.VERSION).put("body", body)
        if (key != null) f.put("mac", HlpCrypto.hex(HlpCrypto.hmac(key, body.toByteArray())))
        return f.toString()
    }

    fun decode(raw: String, key: ByteArray?): HlpMessage {
        if (raw.length > Hlp.MAX_FRAME_CHARS) throw HlpException("BAD_FRAME", "frame too large", true)
        val f = try { JSONObject(raw) } catch (e: Exception) { throw HlpException("BAD_FRAME", "not JSON") }
        val version = f.optString("hlp")
        if (version !in Hlp.SUPPORTED) throw HlpException("UNSUPPORTED_VERSION", "server speaks $version", true)
        val body = f.optString("body", "")
        if (key != null) {
            val expected = HlpCrypto.hex(HlpCrypto.hmac(key, body.toByteArray()))
            if (!HlpCrypto.constantTimeEquals(expected, f.optString("mac"))) throw HlpException("BAD_MAC", "MAC check failed", true)
        }
        val b = try { JSONObject(body) } catch (e: Exception) { throw HlpException("BAD_FRAME", "body not JSON") }
        val type = MessageType.parse(b.optString("type")) ?: throw HlpException("BAD_FRAME", "unknown type ${b.optString("type")}")
        return HlpMessage(
            id = b.getString("id"),
            type = type,
            ts = b.getLong("ts"),
            seq = b.getLong("seq"),
            sessionId = if (b.isNull("session_id")) null else b.optString("session_id"),
            ack = b.optBoolean("ack", false),
            payload = b.optJSONObject("payload") ?: JSONObject(),
        )
    }
}

/** Rejects replayed or re-ordered frames from the server on one connection. */
class ReplayGuard(private val skewMs: Long = 5 * 60_000L, private val clockOffsetMs: () -> Long = { 0L }) {
    private var lastSeq = -1L
    private val seen = LinkedHashSet<String>()

    fun check(m: HlpMessage) {
        val now = System.currentTimeMillis() + clockOffsetMs()
        if (kotlin.math.abs(now - m.ts) > skewMs) throw HlpException("STALE", "timestamp outside window")
        if (m.seq <= lastSeq) throw HlpException("REPLAY", "seq ${m.seq} <= $lastSeq", true)
        if (!seen.add(m.id)) throw HlpException("REPLAY", "duplicate id", true)
        if (seen.size > 512) seen.remove(seen.first())
        lastSeq = m.seq
    }
}
