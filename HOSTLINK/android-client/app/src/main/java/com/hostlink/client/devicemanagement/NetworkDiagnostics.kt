package com.hostlink.client.devicemanagement

import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONArray
import org.json.JSONObject
import java.net.InetAddress
import java.net.URI
import java.util.concurrent.TimeUnit

/** network.diagnostics: DNS + HTTPS round trips to the host, plus local link information. */
class NetworkDiagnostics(private val info: DeviceInfoCollector) {
    fun run(serverUrl: String, wsRttMs: Long): JSONObject {
        val out = JSONObject().put("link", info.network()).put("control_channel_rtt_ms", wsRttMs)
        val host = runCatching { URI(serverUrl).host }.getOrNull()
        if (host != null) {
            val t0 = System.nanoTime()
            val dns = runCatching { InetAddress.getAllByName(host).map { it.hostAddress } }
            out.put("dns", JSONObject().put("host", host).put("ok", dns.isSuccess)
                .put("addresses", JSONArray(dns.getOrDefault(emptyList())))
                .put("ms", (System.nanoTime() - t0) / 1_000_000)
                .put("error", dns.exceptionOrNull()?.message))
        }
        val http = OkHttpClient.Builder().callTimeout(10, TimeUnit.SECONDS).build()
        val samples = JSONArray()
        repeat(3) {
            val t0 = System.nanoTime()
            val r = runCatching { http.newCall(Request.Builder().url("$serverUrl/healthz").build()).execute().use { it.code } }
            samples.put(JSONObject().put("ok", r.getOrNull() == 200).put("status", r.getOrNull())
                .put("ms", (System.nanoTime() - t0) / 1_000_000).put("error", r.exceptionOrNull()?.message))
        }
        return out.put("https_healthz", samples)
    }
}
