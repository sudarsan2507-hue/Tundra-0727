package com.hostlink.client.networking

import android.os.Build
import android.util.Base64
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.util.concurrent.TimeUnit

/** DEVICE_REGISTER: exchanges a one-time pairing code (from the QR) for device credentials over HTTPS. */
object PairingClient {
    data class QrPayload(val server: String, val token: String, val label: String)
    data class Credentials(val deviceId: String, val secret: ByteArray, val wsUrl: String)

    fun parseQr(text: String): QrPayload {
        val o = try { JSONObject(text.trim()) } catch (e: Exception) { throw IllegalArgumentException("Not a HOSTLINK pairing code") }
        require(o.optInt("hostlink") == 1) { "Not a HOSTLINK pairing code" }
        val server = o.getString("server").trimEnd('/')
        require(server.startsWith("https://") || server.startsWith("http://10.0.2.2")) {
            "Server must use HTTPS ($server)"
        }
        return QrPayload(server, o.getString("token"), o.optString("label"))
    }

    /** Blocking; call from a background thread. */
    fun register(qr: QrPayload, deviceName: String, appVersion: String): Credentials {
        val body = JSONObject()
            .put("type", MessageType.DEVICE_REGISTER.name)
            .put("pairing_token", qr.token)
            .put("name", deviceName.take(128))
            .put("model", Build.MODEL)
            .put("manufacturer", Build.MANUFACTURER)
            .put("android_version", Build.VERSION.RELEASE)
            .put("sdk_int", Build.VERSION.SDK_INT)
            .put("app_version", appVersion)
        val http = OkHttpClient.Builder().callTimeout(30, TimeUnit.SECONDS).build()
        val req = Request.Builder()
            .url("${qr.server}/api/v1/devices/register")
            .post(body.toString().toRequestBody("application/json".toMediaType()))
            .build()
        http.newCall(req).execute().use { resp ->
            val text = resp.body?.string().orEmpty()
            if (!resp.isSuccessful) {
                val detail = runCatching { JSONObject(text).optString("detail") }.getOrNull()
                throw IllegalStateException("Pairing failed (${resp.code}): ${detail ?: text.take(200)}")
            }
            val o = JSONObject(text)
            val wsUrl = o.getString("ws_url")
            require(wsUrl.startsWith("wss://") || wsUrl.startsWith("ws://10.0.2.2")) { "Server returned insecure ws_url" }
            return Credentials(o.getString("device_id"), Base64.decode(o.getString("device_secret"), Base64.NO_WRAP), wsUrl)
        }
    }
}
